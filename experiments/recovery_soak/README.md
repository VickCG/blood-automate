# Recovery soak

```sh
python3 experiments/recovery_soak/run_soak.py ./blood-automate ROUNDS SEED
```

Two scheduled workflows run against [an external system](target.py) that performs every request it receives and never deduplicates, so a repeated request is visible. Each round waits a random moment and then does one of: `SIGKILL` the scheduler, `SIGKILL` a worker, `SIGTERM` the scheduler, grant or withdraw the approval a review is waiting for, start a second scheduler, or start one with a broken service file. At the end the triggers are removed, the approval is granted and the scheduler runs until nothing is unfinished.

The run fails on a repeated effect, a succeeded step without an effect, an effect without a step, a succeeded step whose history does not hold exactly one success and its output, a started instant without a run, a run that does not finish, or a process left behind.

[The recorded result](results.json) covers eight seeds of 100 rounds on Ubuntu 24.04. The seeds fix the order of the events, not their timing, so two runs of one seed differ.

An earlier build failed it: a worker killed between saving the last step and saving the run status left that run unfinished for good. The fix has a deterministic test in `tests/serve_test.py`.

Not covered here: a full disk, which `tests/fault_test.py` injects at every write of one run, and power loss.
