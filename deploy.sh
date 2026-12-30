#!/usr/bin/env bash
# deploy.sh - Deploy RepoMind on a fresh Ubuntu EC2 instance
# Usage: ./deploy.sh
set -e

# Ensure required commands are available
command -v git >/dev/null 2>&1 || { echo >&2 "git is required but not installed. Aborting."; exit 1; }
command -v docker >/dev/null 2>&1 || { echo >&2 "docker is required but not installed. Aborting."; exit 1; }
command -v docker-compose >/dev/null 2>&1 || { echo >&2 "docker-compose is required but not installed. Aborting."; exit 1; }

# Clone repository (replace with your repo URL if different)
if [ ! -d "RepoMind" ]; then
  git clone https://github.com/anushramesh/RepoMind.git
  cd RepoMind
else
  cd RepoMind
fi

# Create .env from example if not present
if [ ! -f .env ]; then
  cp .env.example .env
  echo "Please edit .env to set required secrets before proceeding."
  exit 1
fi

# Pull Docker images (build if needed)
docker compose build

# Start services in detached mode
docker compose up -d

echo "Deployment completed."
