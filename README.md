# Zukunft Tradebot

Unified repository for the Zukunft trading platform and its trading engines.

## Repository layout

- `frontend/` — static customer and trading interface, imported from `zukunft-trading-frontend`.
- `backend/` — API and worker services, imported from `zukunft-trading-backend`.
- `strategies/classic/` — rule-based trading bot and Streamlit tooling, imported from `tradebot`.
- `strategies/rl/` — reinforcement-learning research, models, data, and deployment tooling, imported from `RL-tradebot`.

Each component retains its original commit history. Component-specific setup and usage instructions remain in the README inside that component.

## Branch model

- `main` — integrated, deployable monorepo.
- `source/frontend` — exact original frontend history.
- `source/backend` — exact original backend history.
- `source/classic-tradebot` — exact original classic tradebot history.
- `source/rl-tradebot` — exact original RL tradebot history.
- `purpose/*` — preserved demo and customer-specific histories from the original repositories.

New work should normally branch from `main`. The `source/*` branches are historical references and should not receive new feature work.

## Large artifacts

The RL component includes trained models, processed datasets, and reports. They are retained during the initial consolidation so the new repository is complete. A follow-up migration to Git LFS or GitHub Releases is recommended to keep normal clones lightweight.

## Original repositories

The source repositories remain available during verification:

- `RahulSodhi-git/zukunft-trading-frontend`
- `RahulSodhi-git/zukunft-trading-backend`
- `RahulSodhi-git/tradebot`
- `RahulSodhi-git/RL-tradebot`

