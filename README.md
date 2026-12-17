<h1 align="center">
  <img src="screenshots/devforge-banner.svg" width="100%" alt="DevForge AI — Multi-agent development">
</h1>

<p align="center">
  <a href="https://devforge-ai-hazel.vercel.app/"><img alt="Open live demo" src="https://img.shields.io/badge/Open_live_demo-7054D9?style=for-the-badge&amp;logo=vercel&amp;logoColor=white"></a>
  <a href="#quickstart"><img alt="Run locally" src="https://img.shields.io/badge/Run_locally-252B45?style=for-the-badge&amp;logo=gnubash&amp;logoColor=white"></a>
  <a href="#architecture"><img alt="Architecture" src="https://img.shields.io/badge/Architecture-252B45?style=for-the-badge&amp;logo=mermaid&amp;logoColor=white"></a>
</p>

**DevForge AI** turns a plain-English brief into an application you can inspect, edit, and run. DevForge chooses agents for the requested app, checks the generated source and prepares a ZIP. Docker is optional. If a check fails, a repair agent gets the error and the relevant files.

<p align="center">
  <a href="https://github.com/ganeshkumarbuilds/devforge-ai/actions/workflows/ci.yml"><img src="https://github.com/ganeshkumarbuilds/devforge-ai/actions/workflows/ci.yml/badge.svg?branch=master" alt="DevForge CI"></a>
  <img src="https://img.shields.io/badge/React-171C32?style=flat-square&amp;logo=react&amp;logoColor=61DAFB" alt="React">
  <img src="https://img.shields.io/badge/Vite-171C32?style=flat-square&amp;logo=vite&amp;logoColor=B8A0FF" alt="Vite">
  <img src="https://img.shields.io/badge/Python-171C32?style=flat-square&amp;logo=python&amp;logoColor=FFDA74" alt="Python">
  <img src="https://img.shields.io/badge/FastAPI-171C32?style=flat-square&amp;logo=fastapi&amp;logoColor=58D8BF" alt="FastAPI">
  <img src="https://img.shields.io/badge/PostgreSQL-171C32?style=flat-square&amp;logo=postgresql&amp;logoColor=96CAFF" alt="PostgreSQL">
  <img src="https://img.shields.io/badge/Docker-171C32?style=flat-square&amp;logo=docker&amp;logoColor=65BBFF" alt="Docker">
</p>

## See a build in action

![Illustrated counter build showing generated source files, five validation checks, and a live counter advancing from zero to two](screenshots/counter-walkthrough.svg)

*Illustrated walkthrough of the FastAPI counter example.* In a live test, the generated Docker image left out the tests directory. After the packaging fix, an integration test caught a response-format error. A targeted repair fixed the app, and all five checks passed with the original tests.

[Workspace features](#workspace-features) · [Architecture](#architecture) · [Quickstart](#quickstart) · [Testing](#testing) · [Deployment](#deployment)

## Try a first build

Open the [demo](https://devforge-ai-hazel.vercel.app/) or [run DevForge locally](#quickstart). Create an account, choose Python, and enter this prompt on the dashboard.

> Build a FastAPI counter with no database. Serve an HTML page with an Increment button at /. Each click should POST to /increment and display the updated count without reloading. Start at zero. Include offline unit and integration tests for the page and two consecutive increments.

1. **Build** — Follow agent timings and open the console to inspect validation results.
2. **Preview** — Click **Increment** twice. The page should display **2**.
3. **Files** — Ask the file copilot to add a reset button. Review the diff before applying it.
4. **Versions** — Compare snapshots or restore an earlier version. Validate the current source before exporting it.

<details>
<summary>Screenshot gallery · earlier interface</summary>

![Project dashboard showing the prompt editor and stack choices](screenshots/dashboard.png)

![DevForge AI landing page](screenshots/landing-page.png)

| Sign in | Create an account |
| --- | --- |
| ![Sign-in form](screenshots/login.png) | ![Registration form](screenshots/register.png) |

</details>

## Workspace features

| Area | What you can do |
| --- | --- |
| Generation | Expand a prompt into a blueprint, choose models by role, follow live output, and resume a failed generation from completed agents. |
| Architecture | Explore imports, API endpoints, and database relationships. Select a file to see its direct and indirect importers. Save project decisions for future AI edits. |
| Editing | Use CodeMirror for syntax highlighting, search, and undo. Select a preview element, choose its source file, and request a change with a reviewable diff. |
| Quality | Inspect source checks, Docker build output, test results, and HTTP startup. When validation fails, a repair agent receives the error and relevant files. |
| History | Compare versions, restore source snapshots, inspect build logs, and export documentation or a source archive. |
| AI tools | Keep chat history, run focused coding tools, and review an uploaded codebase or a workspace project. Export review findings as a PDF. |
| Delivery | Review release files, create a private GitHub repository, open a pull request, and deploy through a Render blueprint with optional PostgreSQL. |

## Architecture

The React client talks to a FastAPI service. PostgreSQL stores projects, files, agent runs, checkpoints, validation reports, and version history. The API parses generated files without executing them. An optional Docker worker handles runtime verification.

```mermaid
flowchart TB
    UI["React workspace · Vite + CodeMirror"]
    API["FastAPI · Uvicorn"]
    DB[("PostgreSQL")]
    AI["OpenRouter"]
    UI -->|Requests| API
    API -->|Progress events and preview| UI
    API <--> DB

    subgraph pipeline["Generation and validation"]
        Plan["Product manager → Architect"]
        Code["Database → Backend → Frontend"]
        QA["QA engineer"]
        Docs["Documentation"]
        Deploy["Deployment"]
        Check{"Application files, syntax and imports"}
        Repair["Targeted repair"]
        Plan --> Code --> QA
        QA --> Docs
        QA -->|Docker requested| Deploy
        Docs --> Check
        Deploy --> Check
        Check -->|Retryable failure| Repair --> Check
    end

    classDef app fill:#171c32,stroke:#9182e6,color:#f6f4ff
    classDef success fill:#123d39,stroke:#56c7a5,color:#e0fff6
    classDef agent fill:#30265f,stroke:#a895ff,color:#f6f4ff
    class UI,API,AI,DB,GH,Render app
    class Plan,Code,QA,Docs,Deploy,Repair agent
    API --> Plan
    API <-->|Model requests| AI
    Check -->|Passed| Ready["Source ZIP"]
    Ready -->|Optional| Runtime["Docker build, tests and HTTP preview"]
    UI -->|Publish after review| GH["GitHub PR + Actions"]
    GH -->|Merge and connect| Render["Render web service + optional PostgreSQL"]
    class Ready success
```

The planner skips roles for explicitly scoped requests such as `frontend only`, `API only`, or `no database`. Request a Dockerfile explicitly to include the deployment agent. Documentation and deployment can run in parallel after QA. Completed work is saved so a failed generation can resume without repeating successful agents.

## Quickstart

Use **Node.js 20+** with npm, **Python 3.11+**, a PostgreSQL database, and an OpenRouter API key. Generation, source checks and ZIP downloads work without Docker. Only runtime validation and server previews use a Docker worker.

```bash
git clone https://github.com/ganeshkumarbuilds/devforge-ai.git
cd devforge-ai
```

### 1. Configure the API

From the repository root, create the virtual environment and copy the [environment template](server/.env.example).

**Windows PowerShell**

```powershell
cd server
python -m venv .venv
.\.venv\Scripts\Activate.ps1
Copy-Item .env.example .env
```

**macOS or Linux**

```bash
cd server
python3 -m venv .venv
source .venv/bin/activate
cp .env.example .env
```

Edit `server/.env`. Use an existing database and a unique JWT secret. Generate a secret locally with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

```dotenv
DATABASE_URL=postgresql://username:password@localhost:5432/devforge?schema=public
JWT_SECRET=replace_with_generated_secret
OPENROUTER_API_KEY=replace_with_your_key
OPENROUTER_MODEL=openrouter/free
CORS_ORIGIN=http://localhost:5173
```

Keep these credentials in the server environment. For hosted PostgreSQL, use the provider’s connection string and TLS settings.

### 2. Start the backend

In the activated `server` terminal, install dependencies, apply migrations, and start the API.

```bash
python -m pip install -r requirements.txt
python -m app.migrate
python -m uvicorn app.main:app --host 127.0.0.1 --port 5000
```

The migration runner recognizes migrations already recorded by Prisma. If an existing database was created with schema push and has no migration history, verify and baseline its schema before running migrations.

[Health check](http://127.0.0.1:5000/api/health) · [Interactive API docs](http://127.0.0.1:5000/docs) · [OpenAPI schema](http://127.0.0.1:5000/openapi.json)

### 3. Start the frontend

Open a second terminal at the repository root.

```bash
cd client
npm ci
npm run dev
```

Open [localhost:5173](http://localhost:5173). Vite proxies `/api` requests to port `5000`.

<details>
<summary>Model, concurrency, and validation settings</summary>

| Server variable | Default | Purpose |
| --- | --- | --- |
| `OPENROUTER_MODEL` | `openrouter/free` | Default model when a user or role has no override |
| `OPENROUTER_FALLBACK_MODEL` | `openrouter/free` | Alternative model after an interrupted generation. Choose a different ID to enable switching. |
| `OPENROUTER_MAX_CONCURRENCY` | `2` | Concurrent model requests per API process |
| `AGENT_MAX_TOKENS` | `16384` | Upper bound on response tokens. Individual roles can use smaller budgets. |
| `AGENT_FORMAT_MAX_ATTEMPTS` | `3` | Attempts to obtain a complete structured agent response |
| `RUNNER_BUILD_TIMEOUT` | `300` | Docker build timeout in seconds |
| `VALIDATION_AUTO_REPAIR_MAX_RETRIES` | `2` | Automatic repair attempts after a failed build |
| `VALIDATION_ALLOW_UNVALIDATED_DOWNLOAD` | `false` | Whether source ZIP downloads can bypass validation |

</details>

## How validation works

### Generate and check source

Choose **Single HTML** for a self-contained page or **Auto** to infer the stack from the prompt.

> Build a counter in a single HTML file with Add, Subtract and Reset buttons. Use inline CSS and JavaScript.

DevForge uses one frontend agent for this request. Open **Preview** to try a standalone HTML page in a sandboxed frame. Temporary storage resets when you leave the tab. **Deploy** offers a static ZIP for checked standalone pages without hosting configuration. For projects with dependencies, download the ZIP and follow the generated README.

The default workflow checks for application files, parses Python, JavaScript, JSX, TypeScript, TSX, inline JavaScript and selected JSON manifests, and checks supported relative imports. It does not install packages, compile an application bundle, run test suites or verify individual features. The ZIP manifest records the source check status separately from runtime verification.

For a project previously blocked by a missing worker, open it and choose **Check source**. This reuses saved files without calling the model. Fix any reported source errors before exporting.

### Optional Docker worker

Run the following from the server directory on a dedicated, isolated Linux host with Python dependencies installed and a working Docker daemon. Keep database and OpenRouter credentials off this host. Restrict access to the API service, isolate generated workloads from private networks and cloud metadata, and terminate TLS at a reverse proxy with a timeout above the build limit.

1. Generate a shared secret with `python -c "import secrets; print(secrets.token_urlsafe(48))"` and store it as DEVFORGE_RUNNER_TOKEN on both services.
2. Leave DEVFORGE_RUNNER_URL unset on the Docker host. Run `python -m uvicorn app.build_worker:app --host 127.0.0.1 --port 8090` behind the proxy under a service supervisor.
3. Set DEVFORGE_RUNNER_URL on the API to the worker's HTTPS origin and restart the API. Use one persistent worker for builds, tests and previews. HTTP is accepted only for local development on loopback.
4. Open **Preview** on a source-checked project with a Dockerfile. Select **Run optional Docker checks and preview**. A successful local validation does not transfer images to another host.

For runtime checks, generated applications need a root `Dockerfile` and an HTTP server listening on `0.0.0.0:8080`. DevForge checks Python syntax and selected JSON manifests, builds the image, runs configured unit and integration suites, and requests `/` from the running app.

To enable both suites, include `devforge.tests.json` at the generated project root. This example assumes the image contains pytest and both test files.

```json
{
  "unit": ["python", "-m", "pytest", "-q", "tests/test_unit.py"],
  "integration": ["python", "-m", "pytest", "-q", "tests/test_integration.py"]
}
```

Each command runs in a fresh container with networking disabled. A missing suite is marked **skipped**. A build can pass with skipped suites, so review the individual results before release.

If the worker is offline, the checked ZIP remains available. Retry optional runtime checks once the engine is back. If an agent failed during generation, use **Resume** when available. **Rebuild** starts over and clears the current source and run history.

## Testing

[DevForge CI](https://github.com/ganeshkumarbuilds/devforge-ai/actions/workflows/ci.yml) runs on pull requests and pushes to `master`. It tests React workflows in jsdom, builds and lints the client and checks the API against disposable PostgreSQL and Docker services in a separate job. The model responses in CI use test fixtures, so contributors can run the suite without an OpenRouter key.

Run the client checks from `client/`.

```bash
npm run lint
npm test
npm run build
```

Run the backend suite from `server/` with the virtual environment active.

```bash
python -m unittest discover -s tests -v
```

For API coverage, set `DEVFORGE_TEST_DATABASE_URL` to a **disposable PostgreSQL database** whose user can create schemas. Set `DEVFORGE_DOCKER_TESTS=1` to exercise a real container build, preview requests, failed validation, restore, and ZIP download. Tests that require these settings are skipped when the settings are absent.

<details>
<summary>Run the full suite with PostgreSQL and Docker</summary>

**PowerShell**

```powershell
$env:DEVFORGE_TEST_DATABASE_URL = 'postgresql://user:password@localhost:5432/devforge_test'
$env:DEVFORGE_DOCKER_TESTS = '1'
python -m unittest discover -s tests -v
```

**macOS or Linux**

```bash
DEVFORGE_TEST_DATABASE_URL='postgresql://user:password@localhost:5432/devforge_test' \
DEVFORGE_DOCKER_TESTS=1 python -m unittest discover -s tests -v
```

</details>

## Deployment

### Publish a generated project

After validation, open **Deploy** and review the files. The GitHub flow creates a private repository, pushes a branch, and opens a pull request. Use a token with repository and workflow permissions. The generated GitHub Actions workflow builds the image, runs configured suites, and checks the HTTP endpoint.

Merge the pull request, connect the repository to Render, and review the proposed services before provisioning. The blueprint can include PostgreSQL. For an existing Render service, use its service ID and API key to view deployment history and logs, trigger a deploy, or redeploy an earlier commit.

### Host DevForge itself

| Component | Configuration |
| --- | --- |
| Frontend | Build `client/` with `npm ci` and `npm run build`. Publish `client/dist/` with an SPA fallback. Set `VITE_API_BASE_URL` to the public API URL including `/api` before building. |
| API | Use `server/` as the service root. Install `requirements.txt`, run `python -m app.migrate`, and start `python -m uvicorn app.main:app --host 0.0.0.0 --port $PORT`. Set `CORS_ORIGIN` to the frontend origin. |
| Database | Configure `DATABASE_URL` for PostgreSQL. DevForge uses Psycopg connection pooling. |
| Optional runtime worker | Run the worker on dedicated infrastructure with Docker CLI and daemon access. It executes generated code and serves previews. |

## Contributing

Fork the repository, create a branch, and open a pull request with the change, the checks you ran, and screenshots for visible UI changes.

Built by [Ganesh Kumar](https://github.com/ganeshkumarbuilds) for the **Codex Hackathon**.
