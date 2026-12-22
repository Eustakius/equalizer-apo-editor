//! `If:` expressions: the arithmetic and comparison subset the analysis can
//! decide. Anything else (functions, unknown variables) is undetermined.

#[derive(Clone, Debug, PartialEq)]
enum Value {
    Number(f64),
    Text(String),
}

impl Value {
    fn truthy(&self) -> bool {
        match self {
            Value::Number(n) => *n != 0.0,
            Value::Text(t) => !t.is_empty(),
        }
    }
}

#[derive(Clone, Debug, PartialEq)]
enum Token {
    Value(Value),
    Name(String),
    Op(&'static str),
}

/// The expression's truth, or None when it depends on something unknown.
pub fn evaluate_condition(expression: &str, sample_rate: f64, channel_count: usize) -> Option<bool> {
    let tokens = tokenize(expression)?;
    let mut parser = Parser { tokens, at: 0, sample_rate, channel_count };
    let value = parser.or()?;
    (parser.at == parser.tokens.len()).then(|| value.truthy())
}

const OPERATORS: [&str; 16] =
    ["&&", "||", "==", "!=", "<=", ">=", "!", "<", ">", "+", "-", "*", "/", "%", "(", ")"];

fn tokenize(text: &str) -> Option<Vec<Token>> {
    let mut out = Vec::new();
    let mut rest = text.trim();
    while let Some(first) = rest.chars().next() {
        let length;
        if first.is_ascii_digit() || (first == '.' && rest[1..].starts_with(|c: char| c.is_ascii_digit())) {
            let mut end = rest.find(|c: char| !c.is_ascii_digit() && c != '.').unwrap_or(rest.len());
            // An exponent, only when digits follow it.
            if rest[end..].starts_with(['e', 'E']) {
                let sign = usize::from(rest[end + 1..].starts_with(['+', '-']));
                let digits = rest[end + 1 + sign..].bytes().take_while(u8::is_ascii_digit).count();
                if digits > 0 {
                    end += 1 + sign + digits;
                }
            }
            out.push(Token::Value(Value::Number(rest[..end].parse().ok()?)));
            length = end;
        } else if first == '"' || first == '\'' {
            let end = rest[1..].find(first)? + 1;
            out.push(Token::Value(Value::Text(rest[1..end].into())));
            length = end + 1;
        } else if first.is_alphabetic() || first == '_' {
            let end = rest.find(|c: char| !c.is_alphanumeric() && c != '_').unwrap_or(rest.len());
            out.push(match &rest[..end] {
                "and" => Token::Op("&&"),
                "or" => Token::Op("||"),
                "not" => Token::Op("!"),
                word if word.eq_ignore_ascii_case("true") => Token::Value(Value::Number(1.0)),
                word if word.eq_ignore_ascii_case("false") => Token::Value(Value::Number(0.0)),
                word => Token::Name(word.into()),
            });
            length = end;
        } else {
            let op = OPERATORS.into_iter().find(|op| rest.starts_with(op))?;
            out.push(Token::Op(op));
            length = op.len();
        }
        rest = rest[length..].trim_start();
    }
    Some(out)
}

struct Parser {
    tokens: Vec<Token>,
    at: usize,
    sample_rate: f64,
    channel_count: usize,
}

fn number(value: Value) -> Option<f64> {
    if let Value::Number(n) = value { Some(n) } else { None }
}

fn truth(value: bool) -> Value {
    Value::Number(f64::from(u8::from(value)))
}

impl Parser {
    fn take(&mut self, options: &[&'static str]) -> Option<&'static str> {
        match self.tokens.get(self.at) {
            Some(Token::Op(op)) if options.contains(op) => {
                self.at += 1;
                Some(op)
            }
            _ => None,
        }
    }

    // Both sides are always evaluated: an unknown anywhere leaves the whole
    // expression undetermined.
    fn or(&mut self) -> Option<Value> {
        let mut left = self.and()?;
        while self.take(&["||"]).is_some() {
            let right = self.and()?;
            left = truth(left.truthy() || right.truthy());
        }
        Some(left)
    }

    fn and(&mut self) -> Option<Value> {
        let mut left = self.not()?;
        while self.take(&["&&"]).is_some() {
            let right = self.not()?;
            left = truth(left.truthy() && right.truthy());
        }
        Some(left)
    }

    fn not(&mut self) -> Option<Value> {
        if self.take(&["!"]).is_some() {
            return Some(truth(!self.not()?.truthy()));
        }
        self.comparison()
    }

    /// Chains like Python: `a < b < c` means both.
    fn comparison(&mut self) -> Option<Value> {
        let mut left = self.sum()?;
        let mut result = None;
        while let Some(op) = self.take(&["==", "!=", "<=", ">=", "<", ">"]) {
            let right = self.sum()?;
            // Text and numbers do not compare.
            let order = match (&left, &right) {
                (Value::Number(a), Value::Number(b)) => a.partial_cmp(b)?,
                (Value::Text(a), Value::Text(b)) => a.cmp(b),
                _ => return None,
            };
            let ok = match op {
                "==" => order.is_eq(),
                "!=" => order.is_ne(),
                "<=" => order.is_le(),
                ">=" => order.is_ge(),
                "<" => order.is_lt(),
                _ => order.is_gt(),
            };
            result = Some(result.unwrap_or(true) && ok);
            left = right;
        }
        Some(result.map_or(left, truth))
    }

    fn sum(&mut self) -> Option<Value> {
        let mut left = self.product()?;
        while let Some(op) = self.take(&["+", "-"]) {
            let (a, b) = (number(left)?, number(self.product()?)?);
            left = Value::Number(if op == "+" { a + b } else { a - b });
        }
        Some(left)
    }

    fn product(&mut self) -> Option<Value> {
        let mut left = self.unary()?;
        while let Some(op) = self.take(&["*", "/", "%"]) {
            let (a, b) = (number(left)?, number(self.unary()?)?);
            if op != "*" && b == 0.0 {
                return None;
            }
            left = Value::Number(match op {
                "*" => a * b,
                "/" => a / b,
                // The remainder takes the divisor's sign.
                _ => a - b * (a / b).floor(),
            });
        }
        Some(left)
    }

    fn unary(&mut self) -> Option<Value> {
        match self.take(&["+", "-"]) {
            Some("-") => Some(Value::Number(-number(self.unary()?)?)),
            Some(_) => Some(Value::Number(number(self.unary()?)?)),
            None => self.primary(),
        }
    }

    fn primary(&mut self) -> Option<Value> {
        if self.take(&["("]).is_some() {
            let value = self.or()?;
            self.take(&[")"])?;
            return Some(value);
        }
        let token = self.tokens.get(self.at)?.clone();
        self.at += 1;
        match token {
            Token::Value(value) => Some(value),
            Token::Name(name) if name == "sampleRate" => Some(Value::Number(self.sample_rate)),
            Token::Name(name) if name == "channelCount" => Some(Value::Number(self.channel_count as f64)),
            _ => None,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::evaluate_condition;

    #[test]
    fn decides_what_it_can_and_admits_the_rest() {
        let run = |text| evaluate_condition(text, 48000.0, 2);
        assert_eq!(run("sampleRate == 48000"), Some(true));
        assert_eq!(run("sampleRate > 96000 || channelCount == 2"), Some(true));
        assert_eq!(run("!(channelCount == 2) and true"), Some(false));
        assert_eq!(run("!channelCount == 2"), Some(false));
        assert_eq!(run("1 < channelCount < 3"), Some(true));
        assert_eq!(run("-7 % 3 == 2"), Some(true));
        assert_eq!(run("'a' == 'a'"), Some(true));
        assert_eq!(run("1e3 == 1000"), Some(true));
        for unknown in ["", "deviceName == 'x'", "regexSearch('a', 'b')", "1 / 0", "1 +", "'a' == 1", "a = 1", "(1", "1.2.3"] {
            assert_eq!(run(unknown), None, "{unknown}");
        }
    }
}
