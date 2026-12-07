FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY gst2b ./gst2b
RUN pip install --no-cache-dir . && useradd -m gst2b && mkdir /data && chown gst2b /data
USER gst2b
VOLUME /data
EXPOSE 8765
# The app, with your clients and months kept in the mounted /data folder:
#   docker run --rm -p 127.0.0.1:8765:8765 -v "$PWD/gst2b-data:/data" gst2b
# then open http://127.0.0.1:8765. Inside the container it listens on all addresses so the port mapping works;
# the -p 127.0.0.1:... part keeps it reachable from this computer only.
# Command line instead:  docker run --rm -v "$PWD:/data" gst2b run --gstr2b /data/2B.json --books /data/purchases.xlsx --out /data/out --yes
ENTRYPOINT ["gst2b"]
CMD ["app", "--data", "/data", "--host", "0.0.0.0", "--no-browser"]
