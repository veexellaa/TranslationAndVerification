"""Direct JVM class-file emitter for the typed HW4 instruction set."""
from struct import pack

from HW4.analysis import allocation

ARRAY = "ImmutableIntArray"
REF = "LImmutableIntArray;"
OPS = {"+": 0x60, "-": 0x64, "*": 0x68, "/": 0x6C, "neg": 0x74}
COMPARE = {"==": 0x9F, "!=": 0xA0, "<": 0xA1, ">=": 0xA2, ">": 0xA3, "<=": 0xA4}


def u2(n):
    if not 0 <= n <= 65535:
        raise ValueError("Превышен лимит JVM для 16-битного поля")
    return pack(">H", n)


class Pool:
    def __init__(self):
        self.entries = {}

    def add(self, tag, data):
        entry = bytes([tag]) + data
        index = self.entries.setdefault(entry, len(self.entries) + 1)
        return u2(index)

    def utf(self, text):
        data = text.encode("ascii")
        return self.add(1, u2(len(data)) + data)

    def cls(self, name):
        return self.add(7, self.utf(name))

    def method(self, owner, name, descriptor):
        pair = self.add(12, self.utf(name) + self.utf(descriptor))
        return self.add(10, self.cls(owner) + pair)


def descriptor(fn):
    def typ(name):
        return REF if fn.types[name] == "int[]" else "I"

    if len(fn.params) > 255:
        raise ValueError("JVM допускает максимум 255 параметров статического метода")
    result = typ(fn.returns[0])
    if len(fn.returns) > 1:
        result = "[I" if all(typ(n) == "I" for n in fn.returns) else "[Ljava/lang/Object;"
    return "(" + "".join(map(typ, fn.params)) + ")" + result


class Method:
    def __init__(self, pool, owner, signatures, fn):
        self.pool = pool
        self.owner = owner
        self.signatures = signatures
        self.fn = fn
        self.code = bytearray()
        self.labels = {}
        self.jumps = []
        self.slots = {n: i for i, n in enumerate(n for n in fn.types if not n.startswith("%"))}
        base = len(self.slots)
        _, colors = allocation(fn)
        self.slots.update({name: base + color for name, color in colors.items()})

    def number(self, value):
        if -1 <= value <= 5:
            self.code.append(3 + value)
        elif -32768 <= value <= 32767:
            self.code.extend(b"\x11" + pack(">h", value))
        else:
            self.code.extend(b"\x13" + self.pool.add(3, pack(">i", value)))

    def local(self, name, store=False):
        if not isinstance(name, str):
            self.number(name)
            return
        slot = self.slots[name]
        opcode = 0x36 if store else 0x15
        if self.fn.types[name] == "int[]":
            opcode += 4
        if slot > 255:
            self.code.extend(bytes([0xC4, opcode]) + u2(slot))
        else:
            self.code.extend([opcode, slot])

    def jump(self, label):
        self.jumps.append((len(self.code), label))
        self.code.extend(b"\xc8\0\0\0\0")  # goto_w, relative to the opcode

    def invoke(self, opcode, owner, name, signature):
        self.code.append(opcode)
        self.code.extend(self.pool.method(owner, name, signature))

    def unpack(self, destinations, mixed):
        for i, dst in enumerate(destinations):
            self.code.append(0x59)  # dup tuple reference
            self.number(i)
            self.code.append(0x32 if mixed else 0x2E)
            if mixed:
                integer = self.fn.types[dst] == "int"
                self.code.extend(b"\xc0" + self.pool.cls("java/lang/Integer" if integer else ARRAY))
                if integer:
                    self.invoke(0xB6, "java/lang/Integer", "intValue", "()I")
            self.local(dst, store=True)
        self.code.append(0x57)

    def return_values(self, args):
        if len(args) == 1:
            self.local(args[0])
            self.code.append(0xB0 if descriptor(self.fn).endswith(REF) else 0xAC)
            return
        mixed = descriptor(self.fn).endswith("[Ljava/lang/Object;")
        self.number(len(args))
        if mixed:
            self.code.extend(b"\xbd" + self.pool.cls("java/lang/Object"))
        else:
            self.code.extend(b"\xbc\x0a")  # newarray int
        for i, arg in enumerate(args):
            self.code.append(0x59)
            self.number(i)
            self.local(arg)
            if mixed and self.fn.types[self.fn.returns[i]] == "int":
                self.invoke(0xB8, "java/lang/Integer", "valueOf", "(I)Ljava/lang/Integer;")
            self.code.append(0x53 if mixed else 0x4F)
        self.code.append(0xB0)

    def instruction(self, ins):
        op = ins.op
        if op == "ret":
            self.return_values(ins.args)
            return
        if op == "fail":
            error = "java/lang/AssertionError"
            self.code.extend(b"\xbb" + self.pool.cls(error) + b"\x59")
            message = "Funny check failed at %d:%d" % ins.args
            self.code.extend(b"\x13" + self.pool.add(8, self.pool.utf(message)))
            self.invoke(0xB7, error, "<init>", "(Ljava/lang/Object;)V")
            self.code.append(0xBF)
            return
        for arg in ins.args:
            self.local(arg)
        if op == "jmp":
            self.jump(ins.labels[0])
            return
        if op == "br":
            self.code.extend(b"\x99\x00\x08")  # ifeq skips the first goto_w
            self.jump(ins.labels[0])
            self.jump(ins.labels[1])
            return
        if op in OPS:
            self.code.append(OPS[op])
        elif op in COMPARE:
            # if_icmp* +7; iconst_0; goto +4; iconst_1
            self.code.extend([COMPARE[op], 0, 7, 3, 0xA7, 0, 4, 4])
        elif op == "empty":
            self.code.extend(b"\x03\xbc\x0a")
            self.invoke(0xB8, ARRAY, "of", "([I)" + REF)
        elif op in ("get", "length", "set"):
            method, signature = {"get": ("get", "(I)I"), "length": ("length", "()I"),
                                 "set": ("with", "(II)" + REF)}[op]
            self.invoke(0xB6, ARRAY, method, signature)
        elif op == "call":
            signature = self.signatures[ins.callee]
            self.invoke(0xB8, self.owner, ins.callee, signature)
            if len(ins.dst) > 1:
                self.unpack(ins.dst, signature.endswith("[Ljava/lang/Object;"))
                return
        elif op != "mov":
            raise ValueError(f"Неизвестная инструкция {op}")
        self.local(ins.dst[0], store=True)

    def build(self, name):
        # Each instruction starts and ends with an empty operand stack.
        max_stack = 4  # tuple construction: array, duplicate, index, value
        for label, block in self.fn.blocks.items():
            self.labels[label] = len(self.code)
            for ins in block:
                max_stack = max(max_stack, len(ins.args))
                self.instruction(ins)
        if len(self.code) > 65535:
            raise ValueError(f"{name}: размер метода превышает 65535 байт")
        for start, label in self.jumps:
            self.code[start+1:start+5] = pack(">i", self.labels[label] - start)
        locals_count = max(self.slots.values(), default=-1) + 1
        body = u2(max_stack) + u2(locals_count) + pack(">I", len(self.code)) + self.code
        body += u2(0) + u2(0)  # exception table and nested attributes
        header = u2(0x0009) + self.pool.utf(name) + self.pool.utf(self.signatures[name])
        return header + u2(1) + self.pool.utf("Code") + pack(">I", len(body)) + body


def classfile(name, program):
    pool = Pool()
    header = u2(0x0031) + pool.cls(name) + pool.cls("java/lang/Object")
    signatures = {n: descriptor(fn) for n, fn in program.items()}
    methods = [Method(pool, name, signatures, fn).build(n) for n, fn in program.items()]
    # Version 49 uses JVM type inference at branch joins without StackMapTable.
    prefix = pack(">IHH", 0xCAFEBABE, 0, 49) + u2(len(pool.entries) + 1)
    return (prefix + b"".join(pool.entries) + header + u2(0) + u2(0)
            + u2(len(methods)) + b"".join(methods) + u2(0))
