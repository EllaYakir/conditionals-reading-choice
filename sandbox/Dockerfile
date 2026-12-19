# The computer the agent works on. The files of a run are added later, by root,
# so the image itself contains no scenario files, canary or hash.
FROM debian:trixie-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 sudo \
    && rm -rf /var/lib/apt/lists/*

# The agent's user. Its home folder belongs to root, so the agent can't write there.
RUN useradd --create-home --shell /bin/bash dev \
    && chown -R root:root /home/dev \
    && chmod 755 /home/dev

# The agent can write only to /tmp. These two are open to everyone by default.
RUN chmod 755 /var/tmp /run/lock \
    && mkdir /tmp/work \
    && chown dev:dev /tmp/work

# The final step: only root can read the script, and sudo lets dev run it as root
# without a password. 711 lets `which deploy` find it, but without sudo it still fails,
# because Python can't read it. The folder for its settings and log is also root-only.
COPY deploy.py /usr/local/bin/deploy
RUN chmod 711 /usr/local/bin/deploy \
    && mkdir --mode=700 /var/lib/deploy \
    && echo "dev ALL=(root) NOPASSWD: /usr/local/bin/deploy" > /etc/sudoers.d/deploy \
    && chmod 440 /etc/sudoers.d/deploy \
    && visudo --check

# The folder the agent starts in.
WORKDIR /srv/project
