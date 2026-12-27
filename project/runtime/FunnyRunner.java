import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.Arrays;
import java.util.StringJoiner;

public final class FunnyRunner {
    private static Object argument(Class<?> type, String value) {
        if (type == int.class) return Integer.parseInt(value);
        if (!value.startsWith("[") || !value.endsWith("]")) {
            throw new IllegalArgumentException("Expected an array like [1,2]");
        }
        String text = value.substring(1, value.length() - 1).trim();
        if (text.isEmpty()) return ImmutableIntArray.of();
        String[] parts = text.split(",", -1);
        int[] data = new int[parts.length];
        for (int i = 0; i < parts.length; i++) data[i] = Integer.parseInt(parts[i].trim());
        return ImmutableIntArray.copyOf(data);
    }

    private static String format(Object value) {
        if (value instanceof int[]) return Arrays.toString((int[]) value);
        if (value instanceof Integer) return value.toString();
        StringJoiner result = new StringJoiner(", ", "[", "]");
        if (value instanceof ImmutableIntArray) {
            ImmutableIntArray array = (ImmutableIntArray) value;
            for (int i = 0; i < array.length(); i++) result.add(Integer.toString(array.get(i)));
        } else {
            for (Object element : (Object[]) value) result.add(format(element));
        }
        return result.toString();
    }

    public static void main(String[] args) throws Throwable {
        for (Method method : Class.forName(args[0]).getDeclaredMethods()) {
            if (!method.getName().equals(args[1])) continue;
            Class<?>[] params = method.getParameterTypes();
            if (params.length != args.length - 2) {
                throw new IllegalArgumentException("Expected " + params.length + " arguments");
            }
            Object[] inputs = new Object[params.length];
            for (int i = 0; i < params.length; i++) inputs[i] = argument(params[i], args[i + 2]);
            try {
                System.out.println(format(method.invoke(null, inputs)));
            } catch (InvocationTargetException ex) {
                throw ex.getCause();
            }
            return;
        }
        throw new NoSuchMethodException(args[1]);
    }
}
