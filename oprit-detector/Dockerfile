ARG BUILD_FROM
FROM ${BUILD_FROM}

WORKDIR /app

RUN pip install --no-cache-dir onnxruntime numpy pillow

COPY oprit_detector.py coco80.txt yolov8n.onnx ./

EXPOSE 8099

CMD ["python", "oprit_detector.py"]
