# Working in ReleaseRelay

- Run the backend test suite from `backend` with `python -m pytest`.
- Run `npm ci`, `node --test tests/*.test.js` and `npm run build` in `frontend`.
- Use an HTTPX mock transport for automated YouTube, Discord and Telegram tests. Obtain explicit permission before sending a live announcement.
- Keep the deployment single-worker and preserve the SQLite volume and Fernet key across restarts.
