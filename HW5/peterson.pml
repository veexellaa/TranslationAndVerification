bool want[2];
bool inside[2];
bit turn;

active [2] proctype Worker() {
    bit idle;
    do
    :: idle = !idle; idle = !idle
    :: want[_pid] = true;
       turn = 1 - _pid;
       (!want[1 - _pid] || turn == _pid);
       inside[_pid] = true;
       d_step { inside[_pid] = false; want[_pid] = false }
    od
}

ltl mutex { [] !(inside[0] && inside[1]) }
ltl ownership { [] ((inside[0] -> want[0]) && (inside[1] -> want[1])) }
ltl turn_owner { [] ((inside[0] && want[1] -> turn == 0) &&
                   (inside[1] && want[0] -> turn == 1)) }
ltl response0 { [] (want[0] -> <> inside[0]) }
ltl response1 { [] (want[1] -> <> inside[1]) }
