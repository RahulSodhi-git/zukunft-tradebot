<p align="center">
  <img src="assets/zukunft-tradebot-banner.png" alt="Zukunft Tradebot — AI-powered trading platform" width="100%">
</p>

<h1 align="center">Zukunft Tradebot</h1>

<p align="center">
  <strong>One platform. Four focused components. From market research to automated execution.</strong>
</p>

<p align="center">
  <a href="https://github.com/RahulSodhi-git/zukunft-tradebot/actions/workflows/quality.yml"><img alt="Quality checks" src="https://github.com/RahulSodhi-git/zukunft-tradebot/actions/workflows/quality.yml/badge.svg"></a>
  <img alt="Node.js 20+" src="https://img.shields.io/badge/Node.js-20%2B-339933?logo=nodedotjs&logoColor=white">
  <img alt="Python 3.10+" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white">
  <img alt="Docker ready" src="https://img.shields.io/badge/Docker-ready-2496ED?logo=docker&logoColor=white">
  <img alt="Status: active" src="https://img.shields.io/badge/status-active-8A2BE2">
</p>

> [!IMPORTANT]
> This repository is for engineering, research, and demonstration. Trading involves substantial risk. Start with public data, paper trading, or testnet credentials—never funds you cannot afford to lose.

## The platform at a glance

Zukunft Tradebot brings the full project into a single, navigable repository while preserving each component's purpose and history through dedicated branches.

| Component | Purpose | Stack | Start here |
| --- | --- | --- | --- |
| [`frontend/`](frontend/) | Customer-facing trading experience | JavaScript, HTML, CSS | `node test-server.cjs` |
| [`backend/`](backend/) | Accounts, data, and platform APIs | Node.js, PostgreSQL | `npm run dev` |
| [`strategies/classic/`](strategies/classic/) | Interactive analysis across 29 classic strategies | Python, Streamlit | `streamlit run app.py` |
| [`strategies/rl/`](strategies/rl/) | Experimental PPO research and monitoring | Python, Docker, Streamlit | `docker compose up -d --build` |

## Why it stands out

- **End-to-end structure** — interface, API, classic analysis, and reinforcement-learning research in one home.
- **Two strategy tracks** — transparent indicators for exploration and experimental RL for advanced research.
- **Branch-based showcases** — focused branches isolate demos, integrations, and source snapshots without fragmenting the project.
- **Safety-minded defaults** — public data and testnet-first guidance, with credentials kept out of the current tree.
- **Documented architecture** — clear component boundaries make it easier to contribute or extend the platform.

## Architecture

```mermaid
flowchart LR
    U[Trader] --> F[Frontend]
    F --> B[Backend API]
    B --> DB[(PostgreSQL)]
    B --> C[Classic strategies]
    B --> R[RL research lab]
    C --> M[Market data]
    R --> M
    R --> X[Testnet / exchange adapter]
```

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for boundaries, data flow, and recommended integration paths.

## Quick start

Clone the repository, then launch the component you want to explore:

```powershell
git clone https://github.com/RahulSodhi-git/zukunft-tradebot.git
Set-Location zukunft-tradebot
```

<details>
<summary><strong>Frontend</strong></summary>

```powershell
Set-Location frontend
node test-server.cjs
```

Open the address printed in the terminal. The component README includes account, portal, performance, and animation checks.
</details>

<details>
<summary><strong>Backend API</strong></summary>

Requires Node.js 20+ and PostgreSQL.

```powershell
Set-Location backend
Copy-Item .env.example .env
npm install
npm run db:migrate
npm run dev
```

The development server uses port `5050` by default.
</details>

<details>
<summary><strong>Classic strategy dashboard</strong></summary>

```powershell
Set-Location strategies/classic
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
streamlit run app.py
```

Public market analysis does not require an exchange API key.
</details>

<details>
<summary><strong>RL research lab</strong></summary>

Requires Docker Desktop. Use testnet-only credentials while evaluating the system.

```powershell
Set-Location strategies/rl
Copy-Item .env.example .env
docker compose up -d --build
```

The read-only dashboard is exposed on port `8501`. The RL path is experimental; unattended execution and continuous learning are not presented as production-ready.
</details>

## Repository map

```text
zukunft-tradebot/
├── frontend/              # Customer interface
├── backend/               # Platform API and persistence
├── strategies/
│   ├── classic/           # Indicator-based Streamlit analysis
│   └── rl/                # PPO research, dashboard, and Docker setup
├── assets/                # Repository artwork
├── docs/                  # Architecture and project documentation
└── .github/workflows/     # Automated quality checks
```

## Branches with a purpose

| Branch | Focus |
| --- | --- |
| `main` | Unified project and primary documentation |
| `source/frontend` | Imported frontend snapshot |
| `source/backend` | Imported backend snapshot |
| `source/classic-tradebot` | Imported classic-strategy snapshot |
| `source/rl-tradebot` | Imported RL-strategy snapshot |
| `purpose/customer-interface` | Frontend-focused showcase |
| `purpose/customer-worker-integration` | Cross-component integration work |
| `purpose/backend-demo-live-automation` | Backend demonstration and automation |
| `purpose/frontend-demo-live-automation` | Frontend demonstration and automation |

## Security principles

- Never commit `.env` files, API keys, secrets, or live exchange credentials.
- Rotate any credential that has ever appeared in Git history, even if it was later deleted.
- Prefer restricted, IP-allowlisted testnet keys with withdrawals disabled.
- Review [`SECURITY.md`](SECURITY.md) before reporting a vulnerability.

## Project status

The unified repository is active and suitable for development, demos, and research. The classic dashboard and platform components are the clearest entry points. Treat reinforcement-learning execution as experimental until it has undergone independent validation, risk testing, and operational hardening.

## Contributing

Ideas and improvements are welcome. Read [`CONTRIBUTING.md`](CONTRIBUTING.md), open an issue for significant changes, and keep pull requests focused on one component or integration concern.

<p align="center"><strong>Build intelligently. Test safely. Trade responsibly.</strong></p>
