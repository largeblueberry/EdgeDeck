# Jetson Orin Nano

## 첫 확인 명령

결과는 [05_OPEN_QUESTIONS.md](05_OPEN_QUESTIONS.md)의 "보드 정보"에 채운다.

```bash
cat /etc/nv_tegra_release      # L4T 버전 → JetPack 버전
lsb_release -a                 # Ubuntu 버전
free -h; df -h                 # 메모리(8GB/4GB), 저장장치
sudo pip3 install jetson-stats && jtop   # CPU/GPU/메모리/온도/전력 실시간
```

## 알아 둘 점

| 항목 | 내용 | 계획에 주는 의미 |
| --- | --- | --- |
| JetPack 버전 | JetPack 6 = Ubuntu 22.04 → ROS 2 Humble 바로 설치. JetPack 5 = Ubuntu 20.04 → Humble은 소스 빌드나 컨테이너 | 가장 먼저 확인 |
| 펌웨어 함정 | 예전에 출하된 개발 키트는 보드 펌웨어가 JetPack 5 기준이라 JetPack 6 SD 이미지가 바로 부팅되지 않을 수 있다. 펌웨어 업데이트 먼저 | 부팅이 안 돼도 고장이 아니다. 1주차 설치 시간 넉넉히 |
| 메모리 | CPU·GPU 공유 메모리 | SLAM + Nav2 + YOLO 동시 실행 시 메모리가 먼저 병목일 가능성. 4주차 측정 핵심 |
| 저장장치 | microSD는 느리다 | 가능하면 NVMe SSD. 컨테이너 이미지가 크다 |
| 전원 모드 | 모드에 따라 성능이 크게 다르다 | 측정할 때마다 모드를 함께 기록 |
| Isaac ROS | NVIDIA의 Jetson용 GPU 가속 ROS 2 패키지 | 기본 스택을 먼저 돌린 뒤 비교 대상으로만 |

## 측정표 (1주차 산출물)

| 날짜 | 모델 | 형식 (TensorRT) | 입력 크기 | 전원 모드 | 지연 평균 / p99 (ms) | FPS | GPU / CPU % | 보드 전체 메모리 (MB) | 보드 전력 (W) | 온도 (°C) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-16 | yolo26n | FP16 | 1x3x640x640 | MAXN_SUPER | 4.41 / 4.43 | 244 | 97 / 13 | 1948 (대기 1669) | 14.3 (대기 3.2) | 44 → 52 |
| 2026-12-16 | yolo26n | FP32 | 1x3x640x640 | MAXN_SUPER | 7.56 / 7.62 | 138 | 97 / 9 | 1881 (대기 1671) | 15.8 (대기 3.2) | 47 → 55 |
| 2026-12-17 | yolo26n | FP16 | 1x3x640x640 | 25W | 4.77 / 4.79 | 224 | 97 / 13 | 1609 (대기 1326) | 12.8 (대기 3.0) | 41 → 47 |

읽는 법:

- **모델 추론만** 30초 잰 값이다. 입력은 무작위 값이고 카메라 읽기, 전처리, 후처리는 빠져 있다. 실제 FPS는 이보다 낮다
- 정확도는 재지 않았다
- 지연과 FPS는 반복해서 재도 거의 같았다. 메모리, 대기 전력, 시작 온도는 직전에 돌린 작업에 따라 흔들리므로 참고용이다. 비교하려면 보드를 식힌 뒤 잰다
- 표에는 조건마다 한 줄만 적었다. `tools/bench/results`의 나머지 JSON은 같은 조건을 반복해서 잰 것이다
- 25W가 MAXN_SUPER보다 느린 주된 이유는 GPU 클럭 제한으로 보인다. 25W의 GPU 최고 클럭은 918MHz이고, MAXN_SUPER는 제한이 없다 (이 GPU의 최고는 1020MHz). 실제 전력은 두 모드 모두 25W에 못 미쳤다
- 온도는 30초 동안의 변화다. 오래 돌렸을 때의 온도와 성능 저하는 아직 모른다
- 모델은 Ultralytics 공식 배포본(assets v8.4.0)의 `yolo26n.onnx`다
- 엔진 변환은 FP16 기준 약 7분 42초 걸렸다. 엔진은 쓰는 보드에서 만들고 저장해 두고 재사용한다

다시 재기 (모델은 먼저 보드의 `~/bench/models`에 둔다):

```powershell
powershell -ExecutionPolicy Bypass -File tools\bench\bench.ps1 -Board <USER>@<IP> -Model yolo26n.onnx -Precision fp16
```
