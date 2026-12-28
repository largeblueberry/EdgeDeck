# Jetson 초기 설정 명령 정리

2026-12-16에 실제로 실행한 순서입니다. 나중에 그대로 다시 하고, 스크립트(버튼 하나)로 묶기 위한 기록입니다.

- 대상: Jetson Orin Nano Super 개발 키트, JetPack 6.2.1 (L4T 36.4.4), microSD 64GB
- `<...>`는 환경마다 바뀌는 값입니다. 스크립트로 만들 때 입력값이 됩니다
- 왜 이렇게 했는지는 [TROUBLESHOOTING.md](TROUBLESHOOTING.md)의 2026-12-16 항목에 있습니다

## 바뀌는 값

| 이름 | 뜻 | 예 |
| --- | --- | --- |
| `<USER>` | 보드 로그인 이름 | `dev` |
| `<SSID>` | Wi-Fi 이름. 연결하면 nmcli의 연결 이름도 보통 이것과 같습니다 | |
| `<IP>` | 보드에 고정할 주소. 공유기가 자동으로 나눠 주는 범위 밖에서 고르세요 | `192.168.0.50` |
| `<GW>` | 공유기 주소 | `192.168.0.1` |

비밀번호는 문서, 스크립트, 저장소에 적지 마세요. 실행할 때 입력합니다.

## 1. SD 카드 굽기와 첫 부팅 (손으로)

1. JetPack 6.2.1 SD 카드 이미지를 balenaEtcher(관리자 권한)로 구우세요. "포맷하시겠습니까?"가 나오면 취소를 누르세요
2. 모니터 없이 하려면 USB-C로 노트북과 연결하고 전원을 켜세요. 장치 관리자에 COM 포트가 생기면 PuTTY에서 Serial, 속도 `115200`으로 여세요
3. 글자 화면에서 언어, 시간대, 계정, 컴퓨터 이름을 정하세요. Wi-Fi는 건너뛰고 로그인한 뒤에 연결하세요

## 2. 버전 확인

```bash
cat /etc/nv_tegra_release
```

- 뜻: NVIDIA가 만든 리눅스(L4T)의 버전을 출력합니다
- 확인: `R36 (release), REVISION: 4.4` = JetPack 6.2.1

## 3. Wi-Fi 연결

```bash
nmcli dev status                                # 네트워크 장치와 연결 상태
nmcli dev wifi list                             # 주변 Wi-Fi 목록
sudo nmcli --ask dev wifi connect "<SSID>"      # 연결. 비밀번호는 물어볼 때 입력
hostname -I                                     # 지금 받은 IP
```

- 뜻: `nmcli`는 리눅스의 네트워크 설정 도구입니다. 한 번 연결하면 저장되어 부팅 때 자동으로 붙습니다
- `--ask`를 쓰는 이유: 명령에 비밀번호를 직접 적으면 셸 기록에 남습니다

## 4. IP 고정

자동으로 받은 IP는 바뀔 수 있어서, SSH 주소가 변하지 않게 고정합니다.

```bash
ip route | grep default      # 공유기 주소 <GW> 확인
ping -c 3 <IP>               # 응답이 없어야 합니다. 있으면 다른 기기가 쓰는 주소
sudo nmcli con mod "<SSID>" ipv4.method manual ipv4.addresses "<IP>/24" \
  ipv4.gateway "<GW>" ipv4.dns "<GW> 8.8.8.8" wifi.powersave 2 connection.autoconnect yes
sudo nmcli con up "<SSID>"
```

| 부분 | 뜻 |
| --- | --- |
| `con mod` | 저장된 연결의 설정을 바꿉니다. 아직 적용되지는 않습니다 |
| `ipv4.method manual` | 자동(DHCP) 대신 직접 정한 주소를 씁니다 |
| `ipv4.dns` | 도메인 이름을 IP로 바꿔 줄 서버 |
| `wifi.powersave 2` | Wi-Fi 절전을 끕니다. 켜 두면 응답이 늦어질 수 있습니다 |
| `con up` | 바꾼 설정을 적용합니다 |

- 주의: SSH로 실행하면 `con up`에서 창이 멈춥니다. 주소가 바뀐 것이라 정상이고, 새 주소로 다시 접속하세요
- 주의: `ping`에 응답하지 않는 기기도 있어서, 응답이 없다고 반드시 빈 주소는 아닙니다

## 5. SSH 접속 (노트북에서)

```powershell
ssh <USER>@<IP>
```

비밀번호 없이 접속하려면 공개 키를 한 번 등록하세요. 자동화 스크립트에도 필요합니다.

```powershell
Get-Content "$env:USERPROFILE\.ssh\id_ed25519.pub" | ssh <USER>@<IP> "mkdir -p ~/.ssh && chmod 700 ~/.ssh && tr -d '\r' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
```

- 뜻: 노트북의 공개 키를 보드의 "접속 허용 목록"(`authorized_keys`)에 추가합니다. 개인 키는 노트북 밖으로 나가지 않습니다
- `chmod`: 본인만 읽게 합니다. 권한이 느슨하면 SSH가 이 목록을 무시합니다
- `tr -d '\r'`: Windows 줄바꿈 문자를 지웁니다

## 6. 전원 모드

```bash
sudo nvpmodel -m 2      # 2번 = MAXN_SUPER. 재부팅을 물으면 yes
nvpmodel -q             # 현재 모드. 조회는 sudo가 필요 없습니다
```

- 뜻: 보드가 쓸 수 있는 전력과 클럭의 상한을 정합니다. 0 = 15W, 1 = 25W, 2 = MAXN_SUPER, 3 = 7W
- 재부팅해도 유지됩니다. 측정값은 모드에 따라 달라지므로 **측정할 때마다 모드를 함께 적으세요**

## 7. 기본 패키지와 jtop

```bash
sudo apt update              # 설치 가능한 패키지 목록만 새로 받습니다
sudo apt install -y python3-pip python3-pandas python3-yaml python3-pil vim ffmpeg unzip curl fonts-nanum
sudo pip3 install -U jetson-stats
sudo jtop --install-service  # jtop 백그라운드 서비스 등록
exit                         # 다시 접속해야 jtop 그룹 권한이 적용됩니다
```

다시 접속한 뒤:

```bash
systemctl is-active jtop     # active
jtop                         # CPU·GPU·메모리·온도·전력 실시간. q로 종료
jetson_release               # JetPack, 전원 모드, CUDA, TensorRT 버전을 한 번에
```

- `apt upgrade`는 하지 마세요. TensorRT·CUDA 버전이 바뀌면 이전 측정값과 비교할 수 없습니다
- jetson-stats 7.3.0은 패키지를 설치해도 서비스가 등록되지 않았습니다. `--install-service`가 따로 필요했습니다
- 서비스가 `active`인데 `jtop`이 "not active"라고 하면 로그아웃했다가 다시 접속하세요. 설치할 때 추가된 `jtop` 그룹은 새로 로그인해야 적용됩니다 (다시 접속하니 열렸습니다)

## 8. 추론 환경 확인

```bash
python3 -c "import tensorrt as trt, cv2, numpy as np; print(trt.__version__, cv2.__version__, np.__version__)"
ls /usr/src/tensorrt/bin/trtexec /usr/local/cuda/lib64/libcudart.so
```

- 뜻: 파이썬에서 TensorRT를 쓸 수 있는지, 모델 변환 도구 `trtexec`와 CUDA 라이브러리가 있는지 봅니다
- 확인한 값: TensorRT 10.3.0, OpenCV 4.8.0, numpy 1.21.5
- Docker 28.2.2는 따로 설치하지 않았는데 이미 있었습니다

## 9. 로그를 남기고, 접속을 끊어도 돌게 하기

보드에서 한 번만 실행하세요.

```bash
sudo mkdir -p /etc/systemd/journald.conf.d
printf '[Journal]\nStorage=persistent\nSystemMaxUse=200M\n' | sudo tee /etc/systemd/journald.conf.d/10-persistent.conf
sudo systemctl restart systemd-journald
sudo journalctl --flush
sudo loginctl enable-linger "$USER"
```

- 뜻: 시스템 로그를 메모리가 아니라 저장 장치에 최대 200MB까지 남깁니다. 마지막 줄은 SSH를 끊어도 내 서비스가 계속 돌게 합니다
- 왜: 처음 상태에서는 재부팅하면 시스템 로그가 사라졌습니다. 갑자기 꺼진 이유를 나중에 볼 수 없습니다
- 확인:

```bash
journalctl --disk-usage && ls -d /var/log/journal     # 폴더가 보이면 성공
loginctl show-user "$USER" -p Linger                  # Linger=yes
journalctl --list-boots                               # 다음 재부팅 뒤 두 줄 이상이면 성공
```

- 한계: 전원이 갑자기 꺼지면 마지막 몇 분의 기록은 사라질 수 있습니다
- 되돌리기: `sudo rm /etc/systemd/journald.conf.d/10-persistent.conf`, `sudo loginctl disable-linger "$USER"`

## 10. 배포할 프로그램이 쓸 엔진 넣기

엔진은 크고 이 보드에서 만든 것만 쓸 수 있어서 배포에 들어가지 않습니다. `tools/bench`로 한 번 측정하면 엔진이 만들어집니다. 그것을 복사하세요.

```bash
mkdir -p ~/robot/shared/models && cp ~/bench/models/yolo26n_fp16.engine ~/robot/shared/models/
```

## 11. ROS 2 Humble 설치 (`ros-base`)

JetPack 6.2.1은 Ubuntu 22.04(Jammy)라 공식 LTS인 **ROS 2 Humble**을 그대로 설치합니다. GUI가 없는 보드이므로 가벼운 `ros-base`만 깝니다. SSH가 끊겨도 설치가 멈추지 않게 `tmux` 안에서 실행하는 것을 권합니다.

```bash
df -h / && free -h && locale                     # 여유 공간(3GB 이상)과 UTF-8 확인
sudo apt update && sudo apt install -y software-properties-common curl
sudo add-apt-repository -y universe

BASE="https://github.com/ros-infrastructure/ros-apt-source"
VER=$(curl -fsSL -o /dev/null -w '%{url_effective}' "$BASE/releases/latest")
VER=${VER##*/}
curl -fL -o /tmp/ros2.deb "$BASE/releases/download/$VER/ros2-apt-source_${VER}.jammy_all.deb"
sudo dpkg -i /tmp/ros2.deb

sudo apt update
sudo apt install -y ros-humble-ros-base ros-humble-demo-nodes-cpp ros-humble-demo-nodes-py
```

- **주의**: 공식 문서에 있는 `sudo apt upgrade`는 실행하지 않습니다. JetPack의 CUDA·TensorRT·numpy 패키지가 함께 바뀔 수 있습니다(2026-12-18 기준 609개 보류).
- 확인 (C++ `talker` → Python `listener` 토픽 통신):

```bash
source /opt/ros/humble/setup.bash
ros2 run demo_nodes_cpp talker &
ros2 run demo_nodes_py listener &
sleep 3 && ros2 topic list
pkill -f demo_nodes_cpp && pkill -f demo_nodes_py
```

- 시험 중 `kill $!`만으로 노드가 정리되지 않는 경우가 있어(2026-12-18: `kill`이 `No such process`를 낸 뒤에도 출력이 계속됨, 정확한 원인 미확인) 시험 후에는 `pkill`로 정리합니다. 실제 운영은 `systemd`나 `ros2 launch`로 띄웁니다.
- 2026-12-18 실측 (Jetson Orin Nano Super, 추론 서비스 멈춤 상태):
  - 디스크 증가: `22G → 23G` (1 GB 미만, 33G 여유)
  - 메모리(`free -h`): 설치 전 `used 1.5Gi / available 5.7Gi` → `talker`+`listener` 실행 중 `used 1.6Gi / available 5.6Gi` (**0.1 GiB 안팎**, `free -h` 반올림 해상도, Swap `0B`)
  - `talker` → `listener` 로그 출력 시각 차이: `2~4`번 표본 3개 기준 약 `1.7 ~ 3.1 ms` (연결 직후 첫 메시지 1번은 약 `29 ms`, 정밀 지연 측정 아님)
  - EdgeDeck **보드 환경 → 다시 확인**에서 `ROS 2: Humble` 자동 감지 확인

## 확인 버튼

2, 6, 7, 8단계의 확인을 한 번에 합니다. 읽기만 하고 보드 설정은 바꾸지 않습니다. 노트북의 저장소 폴더에서:

```powershell
powershell -ExecutionPolicy Bypass -File tools\board_check\check.ps1 -Board <USER>@<IP>
```

- 먼저 할 것: 5단계의 SSH 키 등록. 안 하면 실행할 때마다 비밀번호를 세 번 묻습니다
- 하는 일: 보드에 파일 복사 → 보드에서 웹 서버 실행 → 브라우저에서 `http://127.0.0.1:8090` 열기. 창을 닫거나 Ctrl+C를 누르면 서버도 꺼집니다
- 화면은 SSH 터널로만 전달됩니다. 보드의 서버는 보드 안(`127.0.0.1`)에서만 열려서, 같은 네트워크의 다른 사람은 볼 수 없습니다
- 다른 사람에게 직접 보여 줄 때만 보드에서 `--serve --host 0.0.0.0`으로 켜세요. 로그인이 없어 같은 네트워크의 누구나 볼 수 있으므로, 보드를 바꾸는 기능은 여기에 넣지 마세요
- 보드에서 바로 쓰기: `python3 ~/board_check/board_check.py` (터미널), `--json` (측정 기록에 붙이기)
- 기준값은 [board_check.py](../tools/board_check/board_check.py) 맨 위에서 고치세요

## 버튼으로 묶을 때

| 단계 | 자동화 | 이유 |
| --- | --- | --- |
| 1 굽기·첫 부팅 | 손으로 | 카드와 케이블을 만져야 하고, 계정을 정해야 합니다 |
| 2 버전 확인 | 자동 | 버전이 다르면 여기서 멈춥니다 |
| 3 Wi-Fi | 손으로 | 네트워크가 있어야 원격 실행이 됩니다 |
| 4 IP 고정 | 마지막에 따로 | 실행 도중 SSH가 끊깁니다 |
| 5 SSH 키 | 보드마다 한 번 | 이후 단계를 비밀번호 없이 실행하기 위한 준비 |
| 6 전원 모드 | 자동 | 이미 2번이면 건너뜁니다. 재부팅이 필요할 수 있습니다 |
| 7 패키지·jtop | 자동 | 이미 있으면 건너뜁니다. 인터넷 필요 |
| 8 환경 확인 | 자동 | 읽기만 하므로 언제든 다시 실행해도 됩니다 |

스크립트가 지킬 것:

1. **여러 번 눌러도 결과가 같습니다**: 바꾸기 전에 현재 상태를 보고, 이미 되어 있으면 건너뜁니다
2. **단계마다 확인합니다**: 명령이 끝났는지가 아니라 위의 "확인" 값이 나왔는지로 성공을 판단합니다
3. **실패하면 그 자리에서 멈추고** 몇 단계인지 알려 줍니다
4. `sudo` 비밀번호를 스크립트에 넣지 않습니다. 보드 앞의 사람이 입력합니다

읽기만 하는 **확인 버튼**을 먼저 만들었습니다. 보드를 바꾸지 않아 안전하고, 팀원 보드가 같은 상태인지 바로 비교할 수 있습니다. **설정 버튼**(6, 7)은 그다음입니다.
