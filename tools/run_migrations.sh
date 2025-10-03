#!/bin/bash
# Migration script for applying database schema changes

set -e

echo "Running database migrations..."

if [ -z "$DATABASE_URL" ]; then
    echo "Error: DATABASE_URL environment variable is not set"
    exit 1
fi

# Apply migration 0001
echo "Applying migration 0001_init.sql..."
psql "$DATABASE_URL" -f db/migrations/0001_init.sql

echo "Migration completed successfully!"
