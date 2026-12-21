# Exposure — stage 1

Build and start (from this folder, `stage-1/`):

```sh
docker build -t exposure . && docker run -p 8080:8080 -e PORT=8080 exposure
```

The service listens on `$PORT` and answers `GET /health` with `200` once ready. Python 3
standard library only; no setup, no network at run time. State is journalled under `/data`
inside the container; to keep it across container replacement, add `-v exposure-data:/data`.

Check that it is up:

```sh
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8080/health   # 200
```

Load a world:

```sh
curl -s -X POST http://localhost:8080/_test/reset -H 'Content-Type: application/json' -d '{
  "teams": [{"team_id": "t1", "token": "team-1"}],
  "deployments": [{"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3]}],
  "feed_token": "feed", "scanner_token": "scan", "ops_token": "ops"}'   # 204
```

Validation self-test (no container needed): `python3 app/validate.py`.
