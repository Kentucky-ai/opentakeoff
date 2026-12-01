# Platform audit checks

Run from the repository root after installing the backend requirements, pytest, frontend and MCP dependencies. Use a
scratch workspace and fictional users.

```sh
ruff check backend --select F,B,E9,PLE,RUF006,RUF013 \
  --ignore F401,F811,B008,B904,B905,B007,B006,F841,E731 --exclude backend/tests
bandit -r backend -x backend/tests,backend/.venv -lll
```

For the frontend audit configuration install `eslint@9`, `eslint-plugin-react`, `eslint-plugin-react-hooks`, and
`globals` alongside `eslint.config.mjs`.
