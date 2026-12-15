//! Python's `shlex.shlex(line, posix=True, punctuation_chars=';&|()<>')` with `whitespace_split = True`, read to
//! the end: the same tokens, `#` comments and errors (an unclosed quote or a trailing backslash gives None).

const PUNCT: &str = ";&|()<>";
const WHITESPACE: &str = " \t\r\n";
const QUOTES: &str = "'\"";

#[derive(Clone, Copy, PartialEq)]
enum State {
    Space,
    Word,
    Punct,
    Quote(char),
    Escape(char),
    Eof,
}

struct Lexer {
    chars: Vec<char>,
    pos: usize,
    pushback: Option<char>,
    state: State,
}

impl Lexer {
    fn next_char(&mut self) -> Option<char> {
        if let Some(c) = self.pushback.take() {
            return Some(c);
        }
        let c = self.chars.get(self.pos).copied();
        if c.is_some() {
            self.pos += 1;
        }
        c
    }

    fn skip_line(&mut self) {
        while let Some(c) = self.chars.get(self.pos).copied() {
            self.pos += 1;
            if c == '\n' {
                break;
            }
        }
    }

    /// One token: Ok(None) at the end, Err on an unclosed quote or escape.
    fn read_token(&mut self) -> Result<Option<String>, ()> {
        let mut quoted = false;
        let mut escaped_state = State::Word;
        let mut token = String::new();
        loop {
            let next = self.next_char();
            match self.state {
                State::Eof => {
                    token.clear();
                    break;
                }
                State::Space => match next {
                    None => {
                        self.state = State::Eof;
                        break;
                    }
                    Some(c) if WHITESPACE.contains(c) => {
                        if !token.is_empty() || quoted {
                            break;
                        }
                    }
                    Some('#') => self.skip_line(),
                    Some('\\') => {
                        escaped_state = State::Word;
                        self.state = State::Escape('\\');
                    }
                    Some(c) if PUNCT.contains(c) => {
                        token = c.to_string();
                        self.state = State::Punct;
                    }
                    Some(c) if QUOTES.contains(c) => self.state = State::Quote(c),
                    Some(c) => {
                        token = c.to_string();
                        self.state = State::Word;
                    }
                },
                State::Quote(q) => {
                    quoted = true;
                    match next {
                        None => return Err(()),
                        Some(c) if c == q => self.state = State::Word,
                        Some('\\') if q == '"' => {
                            escaped_state = self.state;
                            self.state = State::Escape('\\');
                        }
                        Some(c) => token.push(c),
                    }
                }
                State::Escape(e) => {
                    let Some(c) = next else { return Err(()) };
                    if let State::Quote(q) = escaped_state {
                        if c != e && c != q {
                            token.push(e);
                        }
                    }
                    token.push(c);
                    self.state = escaped_state;
                }
                State::Word | State::Punct => match next {
                    None => {
                        self.state = State::Eof;
                        break;
                    }
                    Some(c) if WHITESPACE.contains(c) => {
                        self.state = State::Space;
                        if !token.is_empty() || quoted {
                            break;
                        }
                    }
                    Some('#') => {
                        self.skip_line();
                        self.state = State::Space;
                        if !token.is_empty() || quoted {
                            break;
                        }
                    }
                    Some(c) if self.state == State::Punct => {
                        if PUNCT.contains(c) {
                            token.push(c);
                        } else {
                            if !WHITESPACE.contains(c) {
                                self.pushback = Some(c);
                            }
                            self.state = State::Space;
                            break;
                        }
                    }
                    Some(c) if QUOTES.contains(c) => self.state = State::Quote(c),
                    Some('\\') => {
                        escaped_state = State::Word;
                        self.state = State::Escape('\\');
                    }
                    Some(c) if !PUNCT.contains(c) => token.push(c),
                    Some(c) => {
                        self.pushback = Some(c);
                        self.state = State::Space;
                        if !token.is_empty() || quoted {
                            break;
                        }
                    }
                },
            }
        }
        if !quoted && token.is_empty() {
            return Ok(None);
        }
        Ok(Some(token))
    }
}

/// The tokens of `line`, or None where Python raises ValueError.
pub fn split(line: &str) -> Option<Vec<String>> {
    let mut lexer = Lexer {
        chars: line.chars().collect(),
        pos: 0,
        pushback: None,
        state: State::Space,
    };
    let mut out = Vec::new();
    loop {
        match lexer.read_token() {
            Ok(Some(token)) => out.push(token),
            Ok(None) => return Some(out),
            Err(()) => return None,
        }
    }
}
