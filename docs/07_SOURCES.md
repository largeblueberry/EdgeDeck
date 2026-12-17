# 근거 모음

다른 문서에 쓴 외부 값이 어디에 있는지 적는다. 우리가 잰 값은 [03](03_JETSON_ORIN_NANO.md)과 `tools/bench/results`에 있다.

적는 규칙:

- **링크 + 페이지 안의 위치 + 원문**을 같이 적는다. 페이지가 바뀌어도 원문으로 다시 찾을 수 있다
- 코드는 브랜치가 아니라 **커밋에 고정된 링크**로 적는다 (GitHub에서 줄을 고르고 `y`를 누르면 바뀐다)
- 1차 출처(만든 곳의 문서·코드)를 쓴다. 개인의 보고는 그렇다고 적는다. 출처를 열어 보지 못한 값은 적지 않는다

모두 2026-12-17에 원문을 열어 확인했다.

## 추론 속도

### S1. YOLO26n, Orin Nano Super (Ultralytics)
- 링크: [Jetson 가이드의 Orin Nano Super 표](https://docs.ultralytics.com/guides/nvidia-jetson#nvidia-jetson-orin-nano-super-developer-kit_1)
- 위치: Detailed Comparison Tables → NVIDIA Jetson Orin Nano Super Developer Kit → YOLO26n 탭
- 원문: `TensorRT (FP32) 11.3 0.4770 7.53` / `TensorRT (FP16) 8.1 0.4800 4.57` / `TensorRT (INT8) 5.3 0.4490 3.80` (크기 MB, mAP50-95, 추론 ms)
- 조건: Ultralytics 8.4.33, 전처리·후처리 제외. 전원 모드는 적혀 있지 않다
- 뜻: FP16은 우리 값과 비슷하다. INT8은 0.77ms 빨라지고 정확도가 떨어져 뒤로 미룬다

### S2. RT-DETR, Orin Nano Super (Isaac ROS 3.2)
- 링크: [Performance Summary](https://nvidia-isaac-ros.github.io/v/release-3.2/performance/index.html)
- 위치: 두 번째 표(Graph) → `RT-DETR Object Detection Graph` 행 → `Orin Nano Super 8GB` 열
- 원문: `37.3 fps 37 ms @ 30Hz`
- 버전: [Getting Started → System Requirements](https://nvidia-isaac-ros.github.io/v/release-3.2/getting_started/index.html#system-requirements)에 `JetPack 6.1 and 6.2`. 최신 Isaac ROS는 JetPack 7.2용이라 우리 보드에는 3.2를 본다
- 뜻: 이 모델은 30 FPS에 여유가 거의 없다

## 여러 작업을 같이 돌릴 때

### S3. LiDAR + VSLAM + Nvblox + Nav2 + YOLOv8n (NVIDIA 포럼, 사용자 한 명의 보고)
- 링크: [1번 글(질문)](https://forums.developer.nvidia.com/t/nvblox-map-clearing-issue-and-hardware-bottleneck/362215/1), [2번 글(포럼 운영진 답변)](https://forums.developer.nvidia.com/t/nvblox-map-clearing-issue-and-hardware-bottleneck/362215/2)
- 원문(1번): `all of the 4 cpu cores at 90%, and a ram usage of like 4/5GB out of 8`
- 원문(2번): `VSLAM + nvblox + DNN inference are indeed all GPU-heavy. To run this kind of full Perceptor-style stack on Nano, you'll need to compromise with lower resolution, frame rates, or smaller/fewer models.`
- 주의: 코어가 4개라고 적혀 있는데 우리 보드는 6개다. 전원 모드나 보드가 다를 수 있다
- 뜻: 이 조합은 피하고, CPU를 함께 본다

### S4. Nav2 부하 측정, AGX Orin (Open Navigation)
- 링크: [측정 결과 글](https://opennav.org/news/opennav-robotics-workload-benchmark/#platform-results-analysis), [코드](https://github.com/open-navigation/opennav_robotics_workload_benchmark)
- 위치: Platform Results Analysis
- 원문: `The Orin AGX runs at 93.6% mean CPU utilization, fully saturated with no usable real-time margin.` / `Control-loop scheduling misses average 5.8x per second for the Orin AGX`
- 조건: 3D LiDAR 3대, 2D LiDAR 2대, 깊이 카메라 3대의 지게차 시뮬레이션. Orin Nano 결과는 없다
- 뜻: 값을 옮겨 쓸 수는 없다. "CPU와 놓친 제어 주기를 잰다"는 방법을 가져온다

## 열과 전력

### S5. 온도 한계와 과전류 횟수 (NVIDIA Jetson Linux r36.4)
- 링크: [온도 표](https://docs.nvidia.com/jetson/archives/r36.4/DeveloperGuide/SD/PlatformPowerAndPerformance/JetsonOrinNanoSeriesJetsonOrinNxSeriesAndJetsonAgxOrinSeries.html#thermal-specifications), [과전류 횟수](https://docs.nvidia.com/jetson/archives/r36.4/DeveloperGuide/SD/PlatformPowerAndPerformance/JetsonOrinNanoSeriesJetsonOrinNxSeriesAndJetsonAgxOrinSeries.html#overcurrent-event-status)
- 위치: Thermal Specifications 표의 `cpu-thermal`, `gpu-thermal` 행 / Overcurrent Event Status
- 원문: `SW throttling 99.0 °C`, `HW throttling 103.0 °C`, `SW shutdown 104.5 °C`, `HW shutdown 105.0 °C` / `grep "" /sys/class/hwmon/hwmon<x>/oc*_event_cnt`
- 뜻: 온도가 낮아도 순간 전류 때문에 느려질 수 있다. `bench.py`가 이 횟수를 함께 기록한다

## 안전

### S6. 센서가 끊겼을 때의 Nav2 `collision_monitor`

| 버전 (커밋) | 위치 | 동작 |
| --- | --- | --- |
| `humble` (`c8962f0`) | [source.cpp 77~94줄 `Source::sourceValid`](https://github.com/ros-navigation/navigation2/blob/c8962f09db8a47b4d170240003fd035ec4610643/nav2_collision_monitor/src/source.cpp#L77-L94) → [scan.cpp 65~76줄 `Scan::getData`](https://github.com/ros-navigation/navigation2/blob/c8962f09db8a47b4d170240003fd035ec4610643/nav2_collision_monitor/src/scan.cpp#L65-L76) → [collision_monitor_node.cpp 357~364줄](https://github.com/ros-navigation/navigation2/blob/c8962f09db8a47b4d170240003fd035ec4610643/nav2_collision_monitor/src/collision_monitor_node.cpp#L357-L364) | `Ignoring the source.` 경고를 찍고 그 센서를 뺀다. 기본 동작은 `DO_NOTHING` |
| `main` (`4860440`) | [collision_monitor_node.cpp 452~463줄](https://github.com/ros-navigation/navigation2/blob/48604406b9eba44fd0f2ccaca353bd776085aa4d/nav2_collision_monitor/src/collision_monitor_node.cpp#L452-L463) | `invalid source`로 `STOP` |

- `source_timeout`: Humble [코드 기본값 2.0초(211줄)](https://github.com/ros-navigation/navigation2/blob/c8962f09db8a47b4d170240003fd035ec4610643/nav2_collision_monitor/src/collision_monitor_node.cpp#L211), [예제 설정 5.0초(9줄)](https://github.com/ros-navigation/navigation2/blob/c8962f09db8a47b4d170240003fd035ec4610643/nav2_collision_monitor/params/collision_monitor_params.yaml#L9)
- 뜻: [TROUBLESHOOTING](TROUBLESHOOTING.md)의 2026-12-17 항목

### S7. Nav2 Humble 기본 주기
- 위치: [nav2_params.yaml](https://github.com/ros-navigation/navigation2/blob/c8962f09db8a47b4d170240003fd035ec4610643/nav2_bringup/params/nav2_params.yaml#L115) 115줄 `controller_frequency: 20.0`, 340줄 `smoothing_frequency: 20.0`, 350줄 `velocity_timeout: 1.0`
- 뜻: 제어 주기 하나는 50ms다. 속도 명령이 1초 끊기면 멈추는 것이 기본값이다
