FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY gst2b ./gst2b
RUN pip install --no-cache-dir . && useradd -m gst2b
USER gst2b
WORKDIR /data
# docker run --rm -v "$PWD:/data" gst2b run --gstr2b /data/2B.json --books /data/purchases.xlsx --out /data/out --yes
# docker run --rm -p 127.0.0.1:8765:8765 gst2b demo --dir /tmp/demo --no-open --review --host 0.0.0.0
ENTRYPOINT ["gst2b"]
CMD ["demo", "--dir", "/tmp/gst2b-demo", "--no-open"]
