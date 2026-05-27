## Build custom EPP

```bash
export IMAGE_REGISTRY="us-central1-docker.pkg.dev/bobzetian-gke-dev/azaminference"
make image-build-epp
make image-push-epp
```

## Deploy EPP

```bash
# Define deployment variables
export RELEASE_NAME="custom"
export NAMESPACE="sample-ns"
export GAIE_VERSION="v1.5.0"

helm install ${RELEASE_NAME} \
    oci://registry.k8s.io/gateway-api-inference-extension/charts/standalone \
    -f ../llm-d-setup/custom-epp-deployment.yaml \
    -n ${NAMESPACE} \
    --version ${GAIE_VERSION}
```

## Deploy Model Server

```bash
kubectl apply -f modelserver-deployment.yaml -n ${NAMESPACE}
```

## Send a dummy request
```bash
export IP=$(kubectl get service ${RELEASE_NAME}-epp -n ${NAMESPACE} -o jsonpath='{.spec.clusterIP}')

```
