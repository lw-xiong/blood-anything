### fix: skip a hanging Python unit instead of aborting transfuse
- Enforce the per-unit recorder timeout with a `SIGALRM` alarm in the Python worker, so a function that blocks forever is recorded as skipped with `recorder timed out after Ns` and the remaining units still record.
- Scale the worker subprocess timeout with the unit count so one timed-out unit never kills the whole `transfuse` run before state is saved.
- Regression test records a spinning function alongside a normal one and asserts the normal unit records and the hanging one is reported as timed out.
