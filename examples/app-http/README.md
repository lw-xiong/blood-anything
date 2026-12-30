# Local HTTP app example

```sh
python3 server.py 8099 &
python3 ../../blood_anything.py app record . --http http://127.0.0.1:8099 --cases cases.json
python3 ../../blood_anything.py app replay . --http-base http://127.0.0.1:8099
```

Run a candidate Blood/front-door HTTP service on another port and pass `--http-base` (with optional `--fallback-base`) to compare.
