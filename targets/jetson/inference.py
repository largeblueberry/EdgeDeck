"""TensorRT 엔진을 한 번씩 돌린다. 지금은 카메라 대신 무작위 입력을 쓴다."""
import ctypes
import time

LIBCUDART = "/usr/local/cuda/lib64/libcudart.so"


class Inference:
    """한 번씩 추론하는 실행기. trtexec에는 간격을 두고 돌리는 기능이 없어 따로 둔다."""

    TO_GPU, TO_CPU = 1, 2  # cudaMemcpy의 방향

    def __init__(self, engine):
        import numpy as np
        import tensorrt as trt

        self.cuda = ctypes.CDLL(LIBCUDART)
        runtime = trt.Runtime(trt.Logger(trt.Logger.ERROR))
        self.engine = runtime.deserialize_cuda_engine(engine.read_bytes())
        if self.engine is None:
            raise RuntimeError(f"엔진을 읽지 못함: {engine}")
        self.context = self.engine.create_execution_context()
        self.stream = ctypes.c_void_p()
        self._check(self.cuda.cudaStreamCreate(ctypes.byref(self.stream)))
        self.inputs, self.outputs = [], []  # (GPU 주소, CPU 배열)
        for index in range(self.engine.num_io_tensors):
            name = self.engine.get_tensor_name(index)
            shape = tuple(self.engine.get_tensor_shape(name))
            if min(shape, default=1) < 0:
                raise RuntimeError(f"크기가 정해지지 않은 입출력은 지원하지 않음: {name} {shape}")
            array = np.zeros(shape, trt.nptype(self.engine.get_tensor_dtype(name)))
            pointer = ctypes.c_void_p()
            self._check(self.cuda.cudaMalloc(ctypes.byref(pointer), ctypes.c_size_t(array.nbytes)))
            self.context.set_tensor_address(name, pointer.value)
            if self.engine.get_tensor_mode(name) == trt.TensorIOMode.INPUT:
                array[...] = np.random.rand(*shape)
                self.inputs.append((pointer, array))
                self.input_shape = "x".join(map(str, shape))
            else:
                self.outputs.append((pointer, array))

    @staticmethod
    def _check(code):
        if code != 0:
            raise RuntimeError(f"CUDA 오류 {code}")

    def _copy(self, target, source, size, direction):
        self._check(self.cuda.cudaMemcpy(target, source, ctypes.c_size_t(size), direction))

    def run(self):
        """입력 복사 → 추론 → 출력 복사. 걸린 시간을 ms로 돌려준다."""
        start = time.perf_counter()
        for pointer, array in self.inputs:
            self._copy(pointer, ctypes.c_void_p(array.ctypes.data), array.nbytes, self.TO_GPU)
        if not self.context.execute_async_v3(self.stream.value):
            raise RuntimeError("추론 실패")
        self._check(self.cuda.cudaStreamSynchronize(self.stream))
        for pointer, array in self.outputs:
            self._copy(ctypes.c_void_p(array.ctypes.data), pointer, array.nbytes, self.TO_CPU)
        return (time.perf_counter() - start) * 1000
