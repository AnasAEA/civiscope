#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
image=civiscope-public-link-demo:local
rules_ref=18cafe67f779253d37652573fa0c4854834d9a8b
container=${CIVISCOPE_DEMO_CONTAINER:-civiscope-public-link-run-$$}
network=
child=

remove_job() {
    if test -n "$child"; then
        # Stop the attached client before removing the container. It can wait on a stale attach.
        kill -KILL "$child" 2>/dev/null || true
        wait "$child" 2>/dev/null || true
    fi
    docker rm -f "$container" >/dev/null 2>&1 || true
    if test -n "$network"; then
        docker network rm "$network" >/dev/null
    fi
}

case "${1:-}" in
    build)
        context=$(mktemp -d)
        trap 'rm -rf "$context"' EXIT
        uv export --locked --no-dev --no-editable --no-emit-project > "$context/requirements.txt"
        cp -R src "$context/src"
        repo=$(git rev-parse --show-toplevel)
        if ! git -C "$repo" cat-file -e "$rules_ref^{commit}" 2>/dev/null; then
            echo 'Fetch refs/pull/135/head from origin before building the pinned rules v4 image.' >&2
            exit 2
        fi
        for module in gaps/claims.py gaps/contracts.py gaps/rules.py retrieval/bm25.py; do
            git -C "$repo" show "$rules_ref:apps/api/src/civiscope_api/$module" \
                > "$context/src/civiscope_api/$module"
        done
        cp evaluation/public_web_demo.Dockerfile "$context/Dockerfile"
        cp evaluation/public_web_demo.py evaluation/pilot_dns.py \
            evaluation/public_web_demo_egress.sh "$context/"
        docker build --tag "$image" "$context"
        ;;
    collect)
        shift
        trap remove_job EXIT
        trap 'exit 143' TERM INT
        network=$(docker network create --label civiscope.public-link-demo=1 "$container")
        docker run --name "$container" --rm --pull never --network "$network" \
            --read-only --pids-limit 64 \
            --memory 256m --cpus 1 \
            --security-opt no-new-privileges --cap-drop ALL --cap-add NET_ADMIN \
            --cap-add SETUID --cap-add SETGID --cap-add SETPCAP "$image" "$@" &
        child=$!
        wait "$child"
        child=
        ;;
    analyze)
        shift
        trap remove_job EXIT
        trap 'exit 143' TERM INT
        exec 3<&0
        docker run --name "$container" --rm -i --pull never --network none \
            --read-only --pids-limit 64 \
            --memory 256m --cpus 1 \
            --security-opt no-new-privileges --cap-drop ALL --user 65532:65532 \
            --entrypoint python "$image" /demo/public_web_demo.py analyze "$@" <&3 &
        child=$!
        wait "$child"
        child=
        ;;
    *)
        echo "usage: $0 build | collect HTTPS_URL | analyze < run.json" >&2
        exit 2
        ;;
esac
