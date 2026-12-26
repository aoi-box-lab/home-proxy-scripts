#!/bin/sh
# Generic fetch proxy: /cgi-bin/proxy?url=<urlencoded>
# Returns the upstream body as-is with CORS headers; the receiver selects.

printf 'Access-Control-Allow-Origin: *\r\n'
printf 'Access-Control-Allow-Methods: GET, HEAD, OPTIONS\r\n'
printf 'Access-Control-Allow-Headers: *\r\n'
printf 'Access-Control-Expose-Headers: *\r\n'

if [ "$REQUEST_METHOD" = "OPTIONS" ]; then
    printf 'Status: 204 No Content\r\nContent-Length: 0\r\n\r\n'
    exit 0
fi

fail() {
    printf 'Status: %s\r\n' "$1"
    printf 'Content-Type: text/plain; charset=utf-8\r\n'
    printf 'Cache-Control: no-store\r\n\r\n'
    printf '%s\n' "$2"
    exit 0
}

case "$REQUEST_METHOD" in
    GET|HEAD) ;;
    *) fail "405 Method Not Allowed" "method not allowed" ;;
esac

qs=$QUERY_STRING
case "$qs" in
    url=*) enc=${qs#url=} ;;
    *"&url="*) enc=${qs##*&url=} ;;
    *) fail "400 Bad Request" "missing url" ;;
esac
enc=${enc%%&*}
[ -n "$enc" ] || fail "400 Bad Request" "missing url"

decode() {
    s=$1
    while [ -n "$s" ]; do
        c=${s%"${s#?}"}
        s=${s#?}
        case "$c" in
            %)
                hex=${s%"${s#??}"}
                s=${s#??}
                case "$hex" in
                    [0-9A-Fa-f][0-9A-Fa-f]) ;;
                    *) return 1 ;;
                esac
                n=$((0x$hex))
                printf "\\$(printf '%03o' "$n")"
                ;;
            +) printf ' ' ;;
            *) printf '%s' "$c" ;;
        esac
    done
}

url=$(decode "$enc") || fail "400 Bad Request" "bad url encoding"

case "$url" in
    http://*|https://*) ;;
    *) fail "400 Bad Request" "only http/https" ;;
esac

rest=${url#*://}
hostport=${rest%%/*}
hostport=${hostport%%\?*}
hostport=${hostport%%#*}
case "$hostport" in
    *@*) fail "400 Bad Request" "credentials not allowed" ;;
esac
case "$hostport" in
    \[*\]*)
        host=${hostport#\[}
        host=${host%%\]*}
        ;;
    *)
        host=${hostport%%:*}
        ;;
esac
host=$(printf '%s' "$host" | tr 'A-Z' 'a-z')

case "$host" in
    ""|localhost|*.localhost|*.local|*.internal|0.*|10.*|127.*|169.254.*|192.168.*|::1|fe80:*|fc*:*|fd*:*|0x*)
        fail "403 Forbidden" "private address not allowed" ;;
    172.1[6-9].*|172.2[0-9].*|172.3[01].*)
        fail "403 Forbidden" "private address not allowed" ;;
    100.6[4-9].*|100.[7-9][0-9].*|100.1[01][0-9].*|100.12[0-7].*)
        fail "403 Forbidden" "private address not allowed" ;;
    [0-9]*.[0-9]*.[0-9]*.[0-9]*) ;;
    [0-9]*)
        fail "403 Forbidden" "private address not allowed" ;;
esac

# Allowlist: host must equal a listed domain or be a subdomain of it.
allowed=0
if [ -f /etc/proxy-allowlist.txt ]; then
    while IFS= read -r domain; do
        case "$domain" in ""|\#*) continue ;; esac
        if [ "$host" = "$domain" ]; then allowed=1; break; fi
        case "$host" in *".$domain") allowed=1; break ;; esac
    done < /etc/proxy-allowlist.txt
fi
[ "$allowed" = "1" ] || fail "403 Forbidden" "host not in allowlist"

body=$(mktemp /tmp/proxy-body.XXXXXX) || fail "500 Internal Server Error" "tempfile failed"
hdr=$(mktemp /tmp/proxy-hdr.XXXXXX) || fail "500 Internal Server Error" "tempfile failed"
trap 'rm -f "$body" "$hdr"' EXIT INT TERM

set --
[ -n "$HTTP_RANGE" ] && set -- "$@" -H "Range: $HTTP_RANGE"
[ -n "$HTTP_ACCEPT" ] && set -- "$@" -H "Accept: $HTTP_ACCEPT"
[ -n "$HTTP_ACCEPT_LANGUAGE" ] && set -- "$@" -H "Accept-Language: $HTTP_ACCEPT_LANGUAGE"

status=$(curl -sS -L \
    --proto '=http,https' --proto-redir '=http,https' \
    --max-redirs 5 --connect-timeout 10 --max-time 80 \
    --max-filesize 33554432 \
    -A "${HTTP_USER_AGENT:-YamabikoProxy/1.0}" \
    "$@" -D "$hdr" -o "$body" -w '%{http_code}' "$url" 2>/dev/null)
rc=$?

if [ "$rc" -eq 63 ]; then
    fail "413 Payload Too Large" "over 32MB"
fi
if [ "$rc" -ne 0 ] && { [ "$status" = "000" ] || [ -z "$status" ]; }; then
    fail "502 Bad Gateway" "fetch failed ($rc)"
fi
[ -n "$status" ] && [ "$status" != "000" ] || status=502

header_value() {
    grep -i "^$1:" "$hdr" | tail -n 1 | sed 's/^[^:]*: *//' | tr -d '\r'
}

ctype=$(header_value "Content-Type")
[ -n "$ctype" ] || ctype="application/octet-stream"
crange=$(header_value "Content-Range")
etag=$(header_value "ETag")
lastmod=$(header_value "Last-Modified")
cdisp=$(header_value "Content-Disposition")
length=$(wc -c < "$body" | tr -d ' ')

printf 'Status: %s\r\n' "$status"
printf 'Content-Type: %s\r\n' "$ctype"
printf 'Content-Length: %s\r\n' "$length"
printf 'Cache-Control: no-store\r\n'
[ -n "$crange" ] && printf 'Content-Range: %s\r\n' "$crange"
[ -n "$etag" ] && printf 'ETag: %s\r\n' "$etag"
[ -n "$lastmod" ] && printf 'Last-Modified: %s\r\n' "$lastmod"
[ -n "$cdisp" ] && printf 'Content-Disposition: %s\r\n' "$cdisp"
printf '\r\n'

[ "$REQUEST_METHOD" = "HEAD" ] || cat "$body"
