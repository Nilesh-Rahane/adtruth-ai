# AdTruth AI — Streamlit Cloud Host for the React + Vite Dashboard

Hosts the exact **AdTruth AI** React + Vite dashboard (`frontend/`) inside Streamlit Community Cloud using `st.components.v1.declare_component`, backed by the production FastAPI service at `https://adtruth-ai.onrender.com`.

## Architecture

- `streamlit_app/react_build/`: Pre-built React + Vite production bundle compiled with `VITE_BASE_PATH=./` and `VITE_API_BASE_URL=https://adtruth-ai.onrender.com`.
- `streamlit_app/app.py`: Serves `react_build/` via `st.components.v1.declare_component("adtruth_react_dashboard", path=...)` so the iframe receives a real HTTPS origin (`https://<your-app>.streamlit.app`) rather than `Origin: null`, preserving CORS, CSRF origin checks, and `HttpOnly` session cookies.

## Updating the Embedded React Build

From `D:\AI_Open\frontend`:

```powershell
$env:VITE_BASE_PATH = "./"
$env:VITE_API_BASE_URL = "https://adtruth-ai.onrender.com"
npm run build
Remove-Item -Recurse -Force ..\streamlit_app\react_build -ErrorAction SilentlyContinue
Copy-Item -Recurse -Force dist ..\streamlit_app\react_build
```

## Deployment Requirements (Render Backend)

On Render (`https://adtruth-ai.onrender.com`), ensure:
- `ADTRUTH_CORS_ORIGINS` includes your Streamlit Cloud origin (e.g., `["https://<your-vercel-app>.vercel.app","https://<your-streamlit-app>.streamlit.app"]`).
- `ADTRUTH_SESSION_COOKIE_SAMESITE=none`
- `ADTRUTH_SESSION_COOKIE_SECURE=true`

## Tests

```powershell
cd D:\AI_Open\streamlit_app
python -m pytest -v
```
