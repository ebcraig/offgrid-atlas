# offgrid-atlas-routing: GraphHopper 11.1 serving the car and foot profiles in config.yml. No map data inside.
#   docker run --rm -v /path/to/data:/data:ro ghcr.io/ebcraig/offgrid-atlas-routing
# /data/routing/graph-us is the routing graph (DATA.md has a prebuilt one). compose.yaml runs this beside the viewer.

FROM eclipse-temurin:25-jre AS files
# The same jar and SHA-256 as bootstrap.sh fetches.
ADD --checksum=sha256:8462f758d9ea49edaded557cec5c687a0a24f004ec371cd4daaeb0534824ea33 \
    https://github.com/graphhopper/graphhopper/releases/download/11.1/graphhopper-web-11.1.jar /graphhopper/graphhopper-web.jar
ADD https://raw.githubusercontent.com/graphhopper/graphhopper/11.1/LICENSE.txt /graphhopper/GraphHopper-Apache-2.0.txt
COPY config.yml entrypoint.sh /graphhopper/
# Downloads arrive readable by root only, and the image runs as nobody: set every mode here, explicitly.
RUN chmod 755 /graphhopper /graphhopper/entrypoint.sh \
 && chmod 644 /graphhopper/graphhopper-web.jar /graphhopper/GraphHopper-Apache-2.0.txt /graphhopper/config.yml

FROM eclipse-temurin:25-jre
LABEL org.opencontainers.image.source="https://github.com/ebcraig/offgrid-atlas" \
      org.opencontainers.image.description="Offline directions for offgrid-atlas: GraphHopper 11.1, car and foot. Bring your own routing graph." \
      org.opencontainers.image.licenses="Apache-2.0 AND MIT"
COPY --from=files /graphhopper/ /graphhopper/
EXPOSE 8989
VOLUME /data
USER nobody
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
  CMD ["bash", "-c", "exec 3<>/dev/tcp/127.0.0.1/8989 && printf 'GET /health HTTP/1.0\\r\\n\\r\\n' >&3 && grep -q OK <&3"]
ENTRYPOINT ["/graphhopper/entrypoint.sh"]
CMD ["serve"]
