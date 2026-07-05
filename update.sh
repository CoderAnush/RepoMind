#!/usr/bin/env bash
# update.sh - Update RepoMind deployment on EC2
# Usage: ./update.sh
set -e

# Pull latest changes
git pull origin main || { echo "Git pull failed"; exit 1; }

# Rebuild Docker images
docker compose build

# Restart services
docker compose up -d --remove-orphans

echo "Update completed."
