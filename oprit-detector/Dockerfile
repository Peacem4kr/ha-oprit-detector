FROM python:3.12-slim-bookworm

WORKDIR /app

RUN pip install --no-cache-dir onnxruntime numpy pillow opencv-python-headless

COPY oprit_detector.py labels.txt yolo11s_visdrone.onnx ./
COPY trainer ./trainer

EXPOSE 8099

CMD ["python", "oprit_detector.py"]
