#!/bin/sh
# 보드를 이 앱에서 쓸 수 있게 준비한다. connect.py가 SSH로 보내 실행한다. 보드에 남지 않는다.
#   check         읽기만 한다. 0: 준비됨, 10: 아직, 3: 지원하지 않는 보드
#   setup [공개키]  키를 등록하고 두 가지를 켠다. 0: 됨, 2: 키는 됐지만 sudo가 필요한 일은 실패, 3: 지원하지 않는 보드
# 여러 번 돌려도 결과가 같다. dash에서도 돌아야 하므로 bash 문법을 쓰지 않는다.

ME=$(id -un)
# 라즈베리파이 OS에는 로그를 메모리에만 두는 40-rpi-volatile-storage.conf가 있다. 이름이 뒤인 파일이 이기므로 90으로 시작한다
CONF=/etc/systemd/journald.conf.d/90-edgedeck.conf

supported() {
  command -v systemctl >/dev/null && command -v loginctl >/dev/null \
    && python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' 2>/dev/null
}

lingers() { [ "$(loginctl show-user "$ME" -p Linger 2>/dev/null)" = Linger=yes ]; }

# 재부팅해도 시스템 로그가 남나. 판단은 board_side.py의 keeps_logs와 같다
keeps_logs() {
  storage=$(systemd-analyze cat-config systemd/journald.conf 2>/dev/null | sed -n 's/^Storage=//p' | tail -n 1)
  case "$storage" in
    persistent) true ;;
    ''|auto) [ -d /var/log/journal ] ;;
    *) false ;;
  esac
}

add_key() {
  file="$HOME/.ssh/authorized_keys"
  mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh" && touch "$file" && chmod 600 "$file" || return 1
  key=$(echo "$1" | cut -d ' ' -f 1,2)  # 뒤의 설명은 달라도 같은 키다
  grep -v '^#' "$file" | grep -qF "$key" && return 0
  # 줄바꿈 없이 끝나는 파일에 그냥 붙이면 앞 사람의 키와 한 줄이 되어 둘 다 못 쓴다
  if [ -s "$file" ] && [ -n "$(tail -c 1 "$file")" ]; then echo >> "$file" || return 1; fi
  printf '%s\n' "$1" >> "$file"
}

# root로 도는 부분. $1 계정, $2 설정 파일, $3 로그 설정이 필요하면 yes
AS_ROOT='
set -e
loginctl enable-linger "$1"
if [ "$3" = yes ]; then
  mkdir -p "$(dirname "$2")"
  printf "[Journal]\nStorage=persistent\nSystemMaxUse=200M\n" > "$2"
  chmod 644 "$2"
  systemctl restart systemd-journald
  journalctl --flush
fi
'

supported || exit 3
case "$1" in
  check)
    echo "host=$(uname -n)"
    [ -r /proc/device-tree/model ] && echo "model=$(tr -d '\0' < /proc/device-tree/model)"
    lingers && keeps_logs || exit 10
    ;;
  setup)
    if [ -n "$2" ]; then add_key "$2" || exit 4; fi
    lingers && keeps_logs && exit 0
    logs=yes
    keeps_logs && logs=no
    if [ "$(id -u)" = 0 ]; then
      sh -c "$AS_ROOT" setup "$ME" "$CONF" "$logs" || exit 2
    else
      sudo -p '[EdgeDeck] Board password (sudo) for %u: ' sh -c "$AS_ROOT" setup "$ME" "$CONF" "$logs" || exit 2
    fi
    ;;
  *) exit 64 ;;
esac
