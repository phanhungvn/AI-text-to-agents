FROM python:3.12-slim-bookworm

# Pinned, minimal toolchain for document generation and code execution.
# Everything here runs only inside a gVisor sandbox with no network access.
RUN apt-get update && apt-get install -y --no-install-recommends \
      nodejs \
      npm \
      libreoffice-writer \
      libreoffice-calc \
      libreoffice-impress \
      fonts-dejavu-core \
      fonts-liberation \
      fonts-noto-core \
      fontconfig \
      coreutils \
      ca-certificates \
    && fc-cache -f \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
      python-docx==1.1.2 \
      reportlab==4.2.5 \
      openpyxl==3.1.5 \
      python-pptx==1.0.2 \
      pypdf==5.1.0 \
      matplotlib==3.9.4 \
      pillow==11.0.0 \
      pytest==8.3.4

RUN useradd --uid 10000 --create-home --shell /usr/sbin/nologin sandbox

# Attack-surface reduction: the account-modification helpers have no use here and
# the policy layer plus the runtime both forbid credential changes anyway.
RUN rm -f /usr/bin/passwd /usr/bin/chpasswd /usr/bin/gpasswd /usr/bin/newusers \
         /usr/bin/expiry /usr/bin/chage

# Namespace and mount helpers are how a container escape starts; the workspace is
# already mounted for us, so nothing inside a session needs them.
RUN rm -f /usr/bin/nsenter /usr/bin/unshare /usr/bin/setns /usr/bin/pivot_root \
         /usr/sbin/chroot /bin/mount /bin/umount /usr/bin/newgrp /usr/bin/su

COPY agenttools /opt/agenttools
RUN chmod -R a-w /opt/agenttools && python3 -c "import compileall,sys; sys.exit(0 if compileall.compile_dir('/opt/agenttools', quiet=1) else 1)"

ENV HOME=/tmp \
    TMPDIR=/tmp \
    MPLCONFIGDIR=/tmp/mpl \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    PYTHONDONTWRITEBYTECODE=1

USER 10000:10000
WORKDIR /workspace

CMD ["/bin/sleep", "infinity"]
