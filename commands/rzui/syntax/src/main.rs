//! Read a single module with the same Rinzu parser as the compiler. No
//! dependency resolution, file imports, semantic policy or native loading.
use rinzu_compiler::ast::{Declaration, TypeRefKind};
use rinzu_compiler::{FileId, SourceFile, SourceRange, TypeRef, parse_source};
use std::io::{self, Write};
use std::process::ExitCode;

fn named(ty: &TypeRef) -> String {
    match &ty.kind {
        TypeRefKind::Named(path) => path.join("."),
        _ => "?".into(),
    }
}

fn main() -> io::Result<ExitCode> {
    let mut paths = std::env::args_os().skip(1);
    let input = paths.next().ok_or(io::ErrorKind::InvalidInput)?;
    let output = paths.next().ok_or(io::ErrorKind::InvalidInput)?;
    let source = SourceFile::new(FileId(1), &input, std::fs::read_to_string(&input)?);
    let module = match parse_source(&source) {
        Ok(module) => module,
        Err(errors) => {
            for error in errors {
                let (line, col) = source.line_column(error.primary.start_byte as usize);
                eprintln!("{line}:{col}: {}: {}", error.code.as_str(), error.message);
            }
            return Ok(ExitCode::FAILURE);
        }
    };
    let mut out = io::BufWriter::new(std::fs::File::create(output)?);
    let mut emit = |span: SourceRange, name: &str, ty: &str| {
        let (line, column) = source.line_column(span.start_byte as usize);
        writeln!(out, "{line}:{column}\t{name}\t{ty}")
    };
    for item in module.imports {
        emit(item.range, "-", "import")?;
    }
    for item in module.native_blocks {
        emit(item.range, "-", "native")?;
    }
    for item in module.exports {
        emit(item.range, "-", "export")?;
    }
    for item in module.declarations {
        let kind = match &item {
            Declaration::Function(f) if f.lexical_owner.is_some() => continue,
            Declaration::Function(f) if !f.is_async && f.type_parameters.is_empty() => {
                let params = f
                    .parameters
                    .iter()
                    .map(|p| named(&p.ty))
                    .collect::<Vec<_>>()
                    .join(",");
                format!("({params})->{}", named(&f.result))
            }
            Declaration::Record(r) if r.type_parameters.is_empty() => "record".into(),
            _ => "other".into(),
        };
        emit(item.range(), item.name(), &kind)?;
    }
    out.flush()?;
    Ok(ExitCode::SUCCESS)
}
