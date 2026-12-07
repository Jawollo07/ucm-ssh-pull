# UCM SSH certificate helpers
# Works in Linux, Termux, and MobaXterm local terminal with OpenSSH.
# Load this file from ~/.bashrc:
#   source "$HOME/ucm-ssh-pull/bash/ucm-ssh-aliases.sh"

ucm-ssh() {
    if [[ $# -lt 2 ]]; then
        echo "Usage: ucm-ssh USER HOST [REMOTE_COMMAND ...]" >&2
        return 2
    fi

    local user="$1"
    local host="$2"
    shift 2

    local key="${UCM_SSH_KEY:-$HOME/.ssh/id_ed25519_ucm}"
    local cert="${UCM_SSH_CERT:-${key}-cert.pub}"

    if [[ ! -r "$key" ]]; then
        echo "UCM SSH private key not found: $key" >&2
        return 1
    fi
    if [[ ! -r "$cert" ]]; then
        echo "UCM SSH certificate not found: $cert" >&2
        echo "Run: python3 ucm-ssh-pull.py run" >&2
        return 1
    fi

    command ssh \
        -i "$key" \
        -o "CertificateFile=$cert" \
        -o IdentitiesOnly=yes \
        "$user@$host" "$@"
}

ssh-root() {
    ucm-ssh root "$@"
}

ssh-jannik() {
    ucm-ssh jannik "$@"
}
