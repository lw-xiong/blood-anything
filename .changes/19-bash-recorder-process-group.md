### fix: kill the whole process group when a Bash recording times out
- Run Bash recording in its own session and `killpg` on timeout so a background child holding the output pipes cannot hang the recorder forever.
- Regression test records a function that starts a background `sleep` and asserts the call returns promptly.
