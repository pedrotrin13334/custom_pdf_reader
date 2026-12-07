# Bash completion for pdf_reader.
#
# setup.sh installs this file in the user's bash-completion directory:
#   ~/.local/share/bash-completion/completions/pdf_reader

_pdf_reader_pdf_stems() {
    local cur="$1" file
    while IFS= read -r file; do
        case "$file" in
            *.[pP][dD][fF])
                COMPREPLY+=("${file%.*}")
                ;;
        esac
    done < <(compgen -f -- "$cur" 2>/dev/null)
    while IFS= read -r file; do
        [ -n "$file" ] && COMPREPLY+=("${file%/}/")
    done < <(compgen -d -- "$cur" 2>/dev/null)
}

_pdf_reader_script_files() {
    local cur="$1" file
    while IFS= read -r file; do
        case "$file" in
            *.[tT][xX][tT])
                COMPREPLY+=("$file")
                ;;
        esac
    done < <(compgen -f -- "$cur" 2>/dev/null)
    while IFS= read -r file; do
        [ -n "$file" ] && COMPREPLY+=("${file%/}/")
    done < <(compgen -d -- "$cur" 2>/dev/null)
}

_pdf_reader() {
    local cur prev option i
    local positional=0 create=0
    local options="--help --version --guidelines --list-voices --create --force --detailed "
    options+="--engine --voice --system-voice --rate --cache-dir --no-timestamps"

    cur="${COMP_WORDS[COMP_CWORD]}"
    prev="${COMP_WORDS[COMP_CWORD-1]}"

    case "$prev" in
        --engine)
            COMPREPLY=( $(compgen -W "auto edge system" -- "$cur") )
            return 0
            ;;
        --create)
            _pdf_reader_pdf_stems "$cur"
            return 0
            ;;
        --cache-dir)
            COMPREPLY=( $(compgen -d -- "$cur") )
            return 0
            ;;
        --voice|--system-voice|--rate)
            return 0
            ;;
    esac

    if [[ "$cur" == -* ]]; then
        COMPREPLY=( $(compgen -W "$options" -- "$cur") )
        return 0
    fi

    # Count positional arguments already given, skipping options and the values
    # of options that take an argument.
    for ((i = 1; i < COMP_CWORD; i++)); do
        option="${COMP_WORDS[i]}"
        case "$option" in
            --create)
                create=1
                ((i++))
                ;;
            --engine|--voice|--system-voice|--rate|--cache-dir)
                ((i++))
                ;;
            --*=*)
                ;;
            -*)
                ;;
            *)
                ((positional++))
                ;;
        esac
    done

    # --create is a complete alternative to the positional PDF/script pair.
    if ((create)); then
        return 0
    fi

    if ((positional == 0)); then
        _pdf_reader_pdf_stems "$cur"
    elif ((positional == 1)); then
        _pdf_reader_script_files "$cur"
    else
        COMPREPLY=( $(compgen -d -- "$cur") )
    fi
}

complete -F _pdf_reader pdf_reader
