#!/usr/bin/env bash
# Commit a folder of evidence (screenshots, MP4, GIF, JSON logs) to its own branch and print a URL for each file,
# pinned to that commit, ready to paste into a PR body. The branch shares no history with the code, so the PR's own
# commits never carry the pictures.
#
#   publish_evidence.sh <folder> <branch> [remote] [--dry-run]
#
#   folder   the folder to publish. Hidden files and folders (.run/, .video/) are left out; everything else is published,
#            so keep scratch files, raw WebM and contact sheets in a hidden folder or elsewhere.
#   branch   e.g. evidence/pr-736. A second run adds a commit on top, so earlier URLs keep working.
#   remote   a remote name or URL to push to (default: origin). For a fork PR, the fork, where the author can push.
#   --dry-run  build the commit and print the URLs, but push nothing.
#
# Uses a temporary index, so the working tree, the current branch and the staging area are left alone.
set -euo pipefail

dry=0; args=()
for a in "$@"; do [[ "$a" == "--dry-run" ]] && dry=1 || args+=("$a"); done
dir="${args[0]:?usage: publish_evidence.sh <folder> <branch> [remote] [--dry-run]}"
branch="${args[1]:?usage: publish_evidence.sh <folder> <branch> [remote] [--dry-run]}"
remote="${args[2]:-origin}"
dir="$(cd "$dir" && pwd)"

url="$(git remote get-url "$remote" 2>/dev/null || echo "$remote")"
slug="$(sed -E 's#^(https://[^/]+/|git@[^:]+:|.*/git/)##; s#\.git$##' <<<"$url")"   # owner/repo
[[ "$slug" == */* ]] || { echo "can't read owner/repo from $url" >&2; exit 1; }

# Refuse files that should never be published: env files, keys, anything over 25 MB (GitHub's raw limit is 100 MB,
# but a PR page with large files loads slowly and a recording that long needs cutting anyway).
files="$(cd "$dir" && find . -type f -not -path '*/.*' | sed 's#^\./##' | sort)"
[[ -n "$files" ]] || { echo "nothing to publish in $dir" >&2; exit 1; }
bad="$(cd "$dir" && find . -type f -not -path '*/.*' \( -name '*.env' -o -name '*.pem' -o -name '*.key' -o -name 'id_*' -o -name '*.webm' -o -size +25M \) -print)"
[[ -z "$bad" ]] || { echo "refusing to publish:"$'\n'"$bad" >&2; exit 1; }

parent=()
if git fetch -q "$remote" "refs/heads/$branch" 2>/dev/null; then parent=(-p FETCH_HEAD); fi

index="$(mktemp)"; trap 'rm -f "$index"' EXIT
rm -f "$index"
printf '%s\n' "$files" | GIT_INDEX_FILE="$index" git --work-tree="$dir" add -f --pathspec-from-file=-
tree="$(GIT_INDEX_FILE="$index" git write-tree)"
commit="$(git commit-tree "$tree" ${parent[@]+"${parent[@]}"} -m "Evidence for $branch" -m "Screenshots, recordings and logs referenced from the pull request. Not code.")"

if (( dry )); then
  echo "dry run: commit $commit for $slug $branch (not pushed)" >&2
else
  git push -q "$remote" "$commit:refs/heads/$branch"
  echo "pushed $commit to $slug $branch" >&2
fi

short="${commit:0:12}"
echo "commit: $commit"
printf '%s\n' "$files" | while read -r f; do
  enc="$(python3 -c 'import sys,urllib.parse;print(urllib.parse.quote(sys.argv[1]))' "$f")"
  size="$(du -h "$dir/$f" | cut -f1)"
  echo "$f  ($size)  https://github.com/$slug/raw/$short/$enc"
done
