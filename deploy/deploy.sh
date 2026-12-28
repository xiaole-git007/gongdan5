#!/bin/sh
set -eu
cd "$(dirname "$0")"
test -f .env || { umask 077; sed '/PASSWORD=/d' .env.example > .env; for k in QC REVIEWER ADMIN DB GRAFANA STORE; do echo "${k}_PASSWORD=$(openssl rand -hex 18)" >> .env; done; }
docker compose config -q
nvidia-smi
(cd .. && sha256sum -c models/SHA256SUMS)
docker compose build visual backend frontend
docker compose up -d postgres redis minio qdrant ollama
for n in $(seq 1 30); do docker compose exec -T ollama ollama list && break; sleep 2; done
for model in qwen3-vl:2b qwen3-embedding:0.6b; do docker compose exec -T ollama ollama show "$model" >/dev/null || docker compose exec -T ollama ollama pull "$model"; done
docker compose up -d --no-build --wait --wait-timeout 360
docker compose exec -T visual python -c 'import torch; assert torch.cuda.is_available();print(torch.cuda.get_device_name(),(torch.ones(4,device="cuda")*2).sum())'
docker compose ps
