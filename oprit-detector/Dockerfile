FROM python:3.12-slim-bookworm

WORKDIR /app

RUN pip install --no-cache-dir onnxruntime numpy pillow

COPY oprit_detector.py labels.txt yolo11s_visdrone.onnx ./

EXPOSE 8099

CMD ["python", "oprit_detector.py"]
