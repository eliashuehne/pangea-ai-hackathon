#!/bin/sh
# AuthorizedKeysCommand for the savethecity user: the public SSH keys of the
# GitHub accounts listed in /etc/savethecity/github-users, one per line.
# Keys are cached so a GitHub outage does not lock the team out.
[ "$1" = "savethecity" ] || exit 0
CACHE=/var/cache/savethecity-keys
while read -r user; do
  case "$user" in ''|\#*) continue ;; esac
  case "$user" in *[!A-Za-z0-9-]*) continue ;; esac
  if keys=$(curl -fs --max-time 4 "https://github.com/$user.keys"); then
    printf '%s\n' "$keys" > "$CACHE/$user.tmp" && mv "$CACHE/$user.tmp" "$CACHE/$user"
  fi
  [ -f "$CACHE/$user" ] && sed -n "s/^\(ssh-\|ecdsa-\|sk-\)/restrict &/p" "$CACHE/$user" | sed "s/\$/ github:$user/"
done < /etc/savethecity/github-users
exit 0
