#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
image=civiscope-public-link-demo:local

case "${1:-}" in
    build)
        context=$(mktemp -d)
        trap 'rm -rf "$context"' EXIT
        uv export --locked --no-dev --no-editable --no-emit-project > "$context/requirements.txt"
        cp -R src "$context/src"
        cp evaluation/public_web_demo.Dockerfile "$context/Dockerfile"
        cp evaluation/public_web_demo.py evaluation/pilot_dns.py \
            evaluation/public_web_demo_egress.sh "$context/"
        docker build --tag "$image" "$context"
        ;;
    collect)
        shift
        network=$(docker network create --label civiscope.public-link-demo=1 \
            "civiscope-public-link-demo-$$")
        trap 'docker network rm "$network" >/dev/null' EXIT
        docker run --rm --pull never --network "$network" --read-only --pids-limit 64 \
            --memory 256m --cpus 1 \
            --security-opt no-new-privileges --cap-drop ALL --cap-add NET_ADMIN \
            --cap-add SETUID --cap-add SETGID --cap-add SETPCAP "$image" "$@"
        ;;
    analyze)
        shift
        exec docker run --rm -i --pull never --network none --read-only --pids-limit 64 \
            --memory 256m --cpus 1 \
            --security-opt no-new-privileges --cap-drop ALL --user 65532:65532 \
            --entrypoint python "$image" /demo/public_web_demo.py analyze "$@"
        ;;
    *)
        echo "usage: $0 build | collect HTTPS_URL | analyze < run.json" >&2
        exit 2
        ;;
esac
