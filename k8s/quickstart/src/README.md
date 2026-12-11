# Python SPIRE mTLS demo

This demo runs a Python mTLS server, a registered Python client, and an unregistered Python client. Each pod mounts the local SPIRE Agent Workload API socket at `/run/spire/sockets/agent.sock`.

## Build and deploy

From `k8s/quickstart`:

```sh
docker build -t spire-python-demo:dev src
kubectl apply -f src/demo-namespace.yaml -f src/demo-service-accounts.yaml
bash src/register-demo-workloads.sh
kubectl apply -k src
kubectl rollout status -n spire-demo deployment/spire-demo-server
kubectl rollout status -n spire-demo deployment/spire-demo-client
kubectl rollout status -n spire-demo deployment/spire-demo-unregistered
```

The cluster must be able to use the `spire-python-demo:dev` image. If it does not share the local Docker image store, push the image to a registry reachable by the cluster and replace the image in `demo-workloads.yaml`.

Registration assumes the SPIRE server has already registered its agents with the SPIFFE ID `spiffe://example.org/ns/spire/sa/spire-agent`, and that the server and agents are using trust domain `example.org`. Workload registration is matched by namespace and service account; `demo-unregistered` intentionally has no entry.

## Run the demo

Forward the registered client's small control API. Both demo actions are available through this same port-forward:

```sh
kubectl port-forward -n spire-demo service/spire-demo-client 8080:8080
```

In another terminal:

```sh
curl http://localhost:8080/demo/success
```

Run either request. To see both outcomes concurrently, run each `curl` command in its own terminal while leaving the single port-forward running:

```sh
curl http://localhost:8080/demo/success
curl http://localhost:8080/demo/no-svid
kubectl logs -n spire-demo deployment/spire-demo-server
```

`/demo/success` fetches the registered client's X.509-SVID, performs mTLS, validates the server SPIFFE ID, and returns both SPIFFE IDs. `/demo/no-svid` forwards to the separate workload and follows the same Workload API and mTLS path. Without a matching registration entry, it reports that SPIRE issued no SVID. If you add a registration entry for `demo-unregistered`, it receives its own SPIFFE ID and the same endpoint succeeds; the server authorizes both demo client IDs. To watch both sides, tail the server and unregistered workload logs in other terminals.

To register the unregistered service account and demonstrate the successful case, run:

```sh
kubectl exec -n spire spire-server-0 -- \
  /opt/spire/bin/spire-server entry create \
  -parentID spiffe://example.org/ns/spire/sa/spire-agent \
  -spiffeID spiffe://example.org/ns/spire-demo/sa/demo-unregistered \
  -selector k8s:ns:spire-demo \
  -selector k8s:sa:demo-unregistered
```

Then call `/demo/no-svid` again. It should return `result: authenticated` and the `demo-unregistered` SPIFFE ID. Remove that registration entry to restore the no-SVID failure case.

## Cleanup

```sh
kubectl delete -k src
```

SPIRE registration entries are stored in the server datastore and are not removed when the demo namespace is deleted. Remove them with `spire-server entry delete <entry-id>` after inspecting `spire-server entry show` if you want to clean them up.
