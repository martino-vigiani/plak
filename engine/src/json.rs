//! Lettore JSON minimo: il progetto arriva così com'è nel contratto (camelCase).

#[derive(Debug, Clone)]
pub enum Json {
    Null,
    Bool(bool),
    Num(f64),
    Str(String),
    Arr(Vec<Json>),
    Obj(Vec<(String, Json)>),
}

impl Json {
    pub fn parse(src: &[u8]) -> Result<Json, String> {
        let mut p = P { s: src, i: 0, depth: 0 };
        let v = p.value()?;
        p.ws();
        if p.i != src.len() {
            return Err(format!("JSON: testo in più alla posizione {}", p.i));
        }
        Ok(v)
    }
    pub fn get(&self, key: &str) -> &Json {
        if let Json::Obj(o) = self {
            if let Some((_, v)) = o.iter().find(|(k, _)| k == key) {
                return v;
            }
        }
        &Json::Null
    }
    pub fn arr(&self) -> &[Json] {
        if let Json::Arr(a) = self { a } else { &[] }
    }
    pub fn obj(&self) -> &[(String, Json)] {
        if let Json::Obj(o) = self { o } else { &[] }
    }
    pub fn str(&self) -> Option<&str> {
        if let Json::Str(s) = self { Some(s) } else { None }
    }
    /// Numero finito, anche da booleano o da testo numerico.
    pub fn num(&self) -> Option<f64> {
        match self {
            Json::Num(n) => Some(*n),
            Json::Bool(b) => Some(*b as u8 as f64),
            Json::Str(s) => s.trim().parse().ok(),
            _ => None,
        }
        .filter(|n: &f64| n.is_finite())
    }
    pub fn num_or(&self, d: f64) -> f64 {
        self.num().unwrap_or(d)
    }
    pub fn bool_or(&self, d: bool) -> bool {
        match self {
            Json::Bool(b) => *b,
            Json::Num(n) => *n != 0.0,
            _ => d,
        }
    }
}

struct P<'a> {
    s: &'a [u8],
    i: usize,
    depth: usize,
}

impl P<'_> {
    fn err<T>(&self) -> Result<T, String> {
        Err(format!("JSON non valido alla posizione {}", self.i))
    }
    fn ws(&mut self) {
        while matches!(self.s.get(self.i), Some(b' ' | b'\n' | b'\r' | b'\t')) {
            self.i += 1;
        }
    }
    fn lit(&mut self, t: &str, v: Json) -> Result<Json, String> {
        if self.s[self.i..].starts_with(t.as_bytes()) {
            self.i += t.len();
            Ok(v)
        } else {
            self.err()
        }
    }
    fn value(&mut self) -> Result<Json, String> {
        self.ws();
        match self.s.get(self.i) {
            Some(b'n') => self.lit("null", Json::Null),
            Some(b't') => self.lit("true", Json::Bool(true)),
            Some(b'f') => self.lit("false", Json::Bool(false)),
            Some(b'"') => Ok(Json::Str(self.string()?)),
            Some(b'[') => {
                self.open()?;
                let mut a = Vec::new();
                loop {
                    self.ws();
                    if self.eat(b']') {
                        break;
                    }
                    if !a.is_empty() && !self.eat(b',') {
                        return self.err();
                    }
                    a.push(self.value()?);
                }
                self.depth -= 1;
                Ok(Json::Arr(a))
            }
            Some(b'{') => {
                self.open()?;
                let mut o = Vec::new();
                loop {
                    self.ws();
                    if self.eat(b'}') {
                        break;
                    }
                    if !o.is_empty() && !self.eat(b',') {
                        return self.err();
                    }
                    self.ws();
                    if self.s.get(self.i) != Some(&b'"') {
                        return self.err();
                    }
                    let k = self.string()?;
                    self.ws();
                    if !self.eat(b':') {
                        return self.err();
                    }
                    o.push((k, self.value()?));
                }
                self.depth -= 1;
                Ok(Json::Obj(o))
            }
            Some(b'-' | b'0'..=b'9') => {
                let a = self.i;
                while matches!(self.s.get(self.i), Some(b'-' | b'+' | b'.' | b'e' | b'E' | b'0'..=b'9')) {
                    self.i += 1;
                }
                match std::str::from_utf8(&self.s[a..self.i]).ok().and_then(|t| t.parse().ok()) {
                    Some(n) => Ok(Json::Num(n)),
                    None => self.err(),
                }
            }
            _ => self.err(),
        }
    }
    fn open(&mut self) -> Result<(), String> {
        self.i += 1;
        self.depth += 1;
        if self.depth > 64 { self.err() } else { Ok(()) }
    }
    fn eat(&mut self, c: u8) -> bool {
        let hit = self.s.get(self.i) == Some(&c);
        self.i += hit as usize;
        hit
    }
    fn hex4(&mut self) -> Result<u32, String> {
        let h = self.s.get(self.i..self.i + 4).and_then(|h| std::str::from_utf8(h).ok());
        match h.and_then(|h| u32::from_str_radix(h, 16).ok()) {
            Some(v) => {
                self.i += 4;
                Ok(v)
            }
            None => self.err(),
        }
    }
    fn string(&mut self) -> Result<String, String> {
        self.i += 1;
        let mut out = Vec::new();
        loop {
            let Some(&c) = self.s.get(self.i) else { return self.err() };
            self.i += 1;
            match c {
                b'"' => break,
                b'\\' => {
                    let Some(&e) = self.s.get(self.i) else { return self.err() };
                    self.i += 1;
                    match e {
                        b'n' => out.push(b'\n'),
                        b't' => out.push(b'\t'),
                        b'r' => out.push(b'\r'),
                        b'b' => out.push(8),
                        b'f' => out.push(12),
                        b'u' => {
                            let mut u = self.hex4()?;
                            if (0xd800..0xdc00).contains(&u) && self.s[self.i..].starts_with(b"\\u") {
                                self.i += 2;
                                let lo = self.hex4()?;
                                u = 0x10000 + ((u - 0xd800) << 10) + (lo.wrapping_sub(0xdc00) & 0x3ff);
                            }
                            let ch = char::from_u32(u).unwrap_or('\u{fffd}');
                            out.extend_from_slice(ch.encode_utf8(&mut [0; 4]).as_bytes());
                        }
                        c => out.push(c),
                    }
                }
                c => out.push(c),
            }
        }
        String::from_utf8(out).or_else(|_| self.err())
    }
}
