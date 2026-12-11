#!/usr/bin/env bash
set -euo pipefail

# Git Bash's MSYS runtime rewrites POSIX-looking arguments into Windows paths.
# Preserve the Linux executable path passed through `kubectl exec` unchanged.
export MSYS_NO_PATHCONV=1

SERVER_POD="${1:-spire-server-0}"
AGENT_ID="spiffe://example.org/ns/spire/sa/spire-agent"

create_entry() {
  local service_account="$1"
  local spiffe_id="$2"
  kubectl exec -n spire "$SERVER_POD" -- \
    /opt/spire/bin/spire-server entry create \
    -parentID "$AGENT_ID" \
    -spiffeID "$spiffe_id" \
    -selector k8s:ns:spire-demo \
    -selector "k8s:sa:${service_account}"
}

create_entry demo-server 'spiffe://example.org/ns/spire-demo/sa/demo-server'
create_entry demo-client 'spiffe://example.org/ns/spire-demo/sa/demo-client'

echo "Registered demo-server and demo-client. demo-unregistered intentionally has no entry."
