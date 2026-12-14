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

## 측정표 양식 (1주차 산출물)

| 날짜 | 모델 | 형식 (PyTorch/ONNX/TRT FP16/INT8) | 입력 크기 | 전원 모드 | 지연(ms) | FPS | GPU/CPU % | 메모리 | 온도 | 메모 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | | | | |
