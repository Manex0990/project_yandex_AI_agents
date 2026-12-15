#!/usr/bin/env bash
set -euo pipefail

archive=$1
commit=$2
root=/srv/yandex-agents-staging
service=yandex-agents-staging.service

mkdir -p "$root/releases"
release=$(mktemp -d "$root/releases/$commit.XXXXXX")
tar -xzf "$archive" -C "$release"

python3 -m venv "$release/.venv"
"$release/.venv/bin/python" -m pip install \
  -r "$release/requirements.txt" gunicorn

previous=$(readlink "$root/current" || true)

activate() {
  ln -sfn "$1" "$root/current.next"
  mv -Tf "$root/current.next" "$root/current"
}

activate "$release"

if sudo -n /usr/bin/systemctl restart "$service" &&
   curl --fail --silent --show-error \
     --retry 10 --retry-connrefused --retry-delay 2 --max-time 5 \
     http://127.0.0.1:8000/health; then
  printf '\nDeployed %s\n' "$commit"
  exit 0
fi

echo "Staging deployment failed for $commit" >&2
if [[ -n "$previous" ]]; then
  activate "$previous"
  sudo -n /usr/bin/systemctl restart "$service"
fi
exit 1
