FROM python:3.12-slim

WORKDIR /work
COPY . /src
RUN pip install --no-cache-dir /src

# Mount the Blood compiler/toolchain or install it in the image when running gates.
ENTRYPOINT ["blood-anything"]
CMD ["--help"]
