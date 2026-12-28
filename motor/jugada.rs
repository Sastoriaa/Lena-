//! Qué jugada conviene en una partida doble de Pokémon Champions, probándolas en el simulador.
//!
//! Lee por la entrada varias versiones posibles de la misma partida (lo que no se sabe del rival cambia de una a otra), un dato por
//! línea y separados por tabuladores. En cada una prueba todas las parejas de jugadas de los dos lados, se queda con las que valen, y
//! juega desde ahí muchas partidas hasta el final. Con eso busca el equilibrio: la mezcla que mejor le va aunque el rival adivine.
//!
//! Sale una línea por jugada: `yo|rival`, cuántas de cada 100 gana, con qué frecuencia usarla, la jugada, y qué es lo que peor le va.

use std::collections::BTreeMap;
use std::io::Read;
use std::time::{Duration, Instant};

use vgc_engine::damage::Calculator;
use vgc_engine::data::{Category, MOVES, SPECIES, Target};
use vgc_engine::position::{BattleState, CondState, MoveState, PokemonState, SideState};
use vgc_engine::rng::Rng;
use vgc_engine::{ACTIVE, Battle, Choice, Request};

type Pareja = [Choice; ACTIVE];
const QUEDAN: usize = 14; // jugadas de cada lado que pasan a la segunda vuelta

struct Linea {
    lado: usize,
    jugada: String,
    gana: f64,
    uso: f64,
    teme: String,
}

fn numero<T: std::str::FromStr + Default>(x: &str) -> T {
    x.parse().unwrap_or_default()
}

/// `id:turnos:valor:movimiento`, con lo que haya
fn condicion(x: &str) -> CondState {
    let p: Vec<&str> = x.split(':').collect();
    let mut c = CondState::new(p[0]);
    if let Some(t) = p.get(1).filter(|t| !t.is_empty()) {
        c = c.turns(numero(t));
    }
    if let Some(v) = p.get(2).filter(|v| !v.is_empty()) {
        c = c.value(numero(v));
    }
    if let Some(m) = p.get(3) {
        c.move_id = m.to_string();
    }
    c
}

fn pokemon(datos: &[&str]) -> PokemonState {
    let mut p = PokemonState::new(datos[0], &[]);
    for d in &datos[1..] {
        let (clave, x) = d.split_once('=').unwrap_or((d, ""));
        let lista = || x.split(',').filter(|y| !y.is_empty());
        match clave {
            "base" => p.base_species = Some(x.into()),
            "naturaleza" => p.nature = x.into(),
            "puntos" => lista().take(6).enumerate().for_each(|(i, y)| p.stat_points[i] = numero(y)),
            "vida" => {
                p.hp_percent = Some(numero(x));
                p.fainted = p.hp_percent == Some(0.0);
            }
            "estado" => p.status = x.into(),
            "estado_turnos" => p.status_turns = numero(x),
            "veneno" => p.toxic_stage = numero(x),
            "cambios" => lista().take(7).enumerate().for_each(|(i, y)| p.boosts[i] = numero(y)),
            "objeto" => p.item = x.into(),
            "perdio" => p.last_item = x.into(),
            "habilidad" => p.ability = x.into(),
            "movimientos" => p.moves = lista().map(MoveState::new).collect(),
            "efectos" => p.volatiles = lista().map(condicion).collect(),
            "recien" => {
                p.move_actions = Some(0);
                p.active_turns = Some(0);
            }
            _ => {}
        }
    }
    p
}

fn leer(texto: &str) -> Vec<BattleState> {
    let mut mundos: Vec<BattleState> = Vec::new();
    for linea in texto.lines() {
        let p: Vec<&str> = linea.split('\t').collect();
        if p[0] == "mundo" {
            mundos.push(BattleState { turn: 1, sides: [SideState::new(vec![]), SideState::new(vec![])], ..Default::default() });
            continue;
        }
        let Some(m) = mundos.last_mut() else { continue };
        match p[0] {
            "turno" => m.turn = numero::<u16>(p[1]).max(1),
            "clima" => m.weather = Some(condicion(p[1])),
            "terreno" => m.terrain = Some(condicion(p[1])),
            "raro" => m.pseudo_weather.push(condicion(p[1])),
            "lado" => m.sides[numero::<usize>(p[1]).min(1)].conditions.push(condicion(p[2])),
            "mon" => m.sides[numero::<usize>(p[1]).min(1)].pokemon.push(pokemon(&p[2..])),
            _ => {}
        }
    }
    for m in &mut mundos {
        let falta = |s: &SideState| s.pokemon.iter().take(ACTIVE).any(|p| p.fainted) && s.pokemon.iter().skip(ACTIVE).any(|p| !p.fainted);
        if m.sides.iter().any(falta) {
            m.request = Request::Switch; // hay que poner a otro antes de seguir
        }
    }
    mundos
}

fn nombre(b: &Battle, lado: usize, c: Pareja) -> String {
    let especie = |r| SPECIES[b.mon(r).species as usize].name;
    let mut partes = Vec::new();
    for (pos, x) in c.into_iter().enumerate() {
        let quien = b.active(lado, pos);
        match x {
            Choice::Pass => {}
            Choice::Switch { to } => {
                let s = &b.sides[lado];
                let entra = SPECIES[s.team[s.order[to as usize] as usize].species as usize].name;
                partes.push(format!("{} sale y entra {entra}", especie(quien)));
            }
            Choice::Move { slot, target, mega } => {
                let m = &MOVES[b.mon(quien).moves[slot as usize].id as usize];
                let a = match target {
                    1 | 2 => format!(" a {}", especie(b.active(1 - lado, target as usize - 1))),
                    -1 | -2 if (-target - 1) as usize != pos => " a su compañero".into(),
                    _ => String::new(),
                };
                partes.push(format!("{} {}{a}{}", especie(quien), m.name, if mega { " megaevolucionando" } else { "" }));
            }
        }
    }
    partes.join(" + ")
}

/// Cómo va la partida para el lado 0, de 0 a 1: se usa si no llega a acabarse.
fn como_va(b: &Battle) -> f64 {
    if b.ended {
        return b.winner.map_or(0.5, |g| if g == 0 { 1.0 } else { 0.0 });
    }
    let v = [0, 1].map(|l| {
        let s = &b.sides[l];
        s.team[..s.n as usize].iter().filter(|p| !p.fainted).map(|p| 0.35 + 0.65 * p.hp as f64 / p.max_hp().max(1) as f64).sum::<f64>()
    });
    1.0 / (1.0 + (-1.6 * (v[0] - v[1])).exp())
}

/// Lo que haría un jugador que sabe pegar: casi siempre el golpe que más rinde, y a veces cualquier otra cosa.
fn a_ojo(b: &Battle, lado: usize, r: &mut Rng, cuentas: &mut Calculator) -> Pareja {
    let mut c = [Choice::Pass; ACTIVE];
    for pos in 0..ACTIVE {
        let legales = b.legal_choices(lado, pos);
        if legales.is_empty() {
            continue;
        }
        if b.request != Request::Move || r.chance(1, 6) {
            c[pos] = legales[r.below(legales.len() as u32) as usize];
            continue;
        }
        let quien = b.active(lado, pos);
        let mut mejor = (-1.0f32, legales[0]);
        for &x in &legales {
            let Choice::Move { slot, target, mega } = x else { continue };
            let id = b.mon(quien).moves[slot as usize].id;
            let m = &MOVES[id as usize];
            let mut vale = r.below(100) as f32 / 1000.0 + if mega { 0.05 } else { 0.0 };
            if m.category == Category::Status {
                vale += 0.12;
            } else {
                for foe in 0..ACTIVE {
                    if target == 0 || target as usize == foe + 1 {
                        if let Some(k) = cuentas.calc(quien, id, b.active(1 - lado, foe)) {
                            vale += k.expected / k.hp.max(1) as f32 + 0.6 * k.ko;
                        }
                    }
                }
                if m.target == Target::AllAdjacent {
                    if let Some(k) = cuentas.calc(quien, id, b.active(lado, 1 - pos)) {
                        vale -= k.expected / k.hp.max(1) as f32 + 0.6 * k.ko;
                    }
                }
            }
            if vale > mejor.0 {
                mejor = (vale, x);
            }
        }
        c[pos] = mejor.1;
    }
    if b.joint_ok(lado, &c) {
        return c;
    }
    let todas = b.joint_choices(lado);
    if todas.is_empty() { [Choice::Pass; ACTIVE] } else { todas[r.below(todas.len() as u32) as usize] }
}

fn semilla(r: &mut Rng) -> Rng {
    Rng::from_words([0; 4].map(|_: u16| r.below(65536) as u16))
}

/// Hace la jugada y sigue la partida: `turnos` más, o hasta que acabe.
fn jugar(b: &Battle, c: [Pareja; 2], turnos: u16, r: &mut Rng) -> Option<f64> {
    let mut b = *b;
    b.rng = semilla(r);
    b.choose(c).ok()?;
    let tope = b.turn + turnos;
    while !b.ended && b.turn < tope {
        let mut cuentas = Calculator::new(b);
        let c = [a_ojo(&b, 0, r, &mut cuentas), a_ojo(&b, 1, r, &mut cuentas)];
        if b.choose(c).is_err() {
            break;
        }
    }
    Some(como_va(&b))
}

/// Equilibrio de la tabla (gana el de las filas), repasando muchas veces lo que habría convenido más.
fn equilibrio(t: &[Vec<f64>]) -> (Vec<f64>, Vec<f64>) {
    let (n, m) = (t.len(), t[0].len());
    let (mut pena_f, mut pena_c) = (vec![0.0f64; n], vec![0.0f64; m]);
    let (mut suma_f, mut suma_c) = (vec![0.0f64; n], vec![0.0f64; m]);
    let mezcla = |pena: &[f64]| {
        let total: f64 = pena.iter().map(|x| x.max(0.0)).sum();
        pena.iter().map(|x| if total > 0.0 { x.max(0.0) / total } else { 1.0 / pena.len() as f64 }).collect::<Vec<_>>()
    };
    for vuelta in 1..=600 {
        let (f, c) = (mezcla(&pena_f), mezcla(&pena_c));
        let da_f: Vec<f64> = t.iter().map(|fila| fila.iter().zip(&c).map(|(x, y)| x * y).sum()).collect();
        let da_c: Vec<f64> = (0..m).map(|j| (0..n).map(|i| t[i][j] * f[i]).sum()).collect();
        let v: f64 = da_f.iter().zip(&f).map(|(x, y)| x * y).sum();
        for i in 0..n {
            pena_f[i] = (pena_f[i] + da_f[i] - v).max(0.0);
            suma_f[i] += f[i] * vuelta as f64;
        }
        for j in 0..m {
            pena_c[j] = (pena_c[j] + v - da_c[j]).max(0.0);
            suma_c[j] += c[j] * vuelta as f64;
        }
    }
    let uno = |s: Vec<f64>| {
        let total: f64 = s.iter().sum();
        s.into_iter().map(|x| x / total).collect()
    };
    (uno(suma_f), uno(suma_c))
}

fn mejores(vale: Vec<f64>, uso: &[f64], n: usize) -> Vec<usize> {
    let mut o: Vec<usize> = (0..vale.len()).collect();
    o.sort_by(|&a, &b| (vale[b] + 0.5 * uso[b]).total_cmp(&(vale[a] + 0.5 * uso[a])));
    o.truncate(n);
    o
}

fn pensar(estado: &BattleState, k: u16, hasta: Instant) -> Result<(Vec<Linea>, u32), String> {
    let b = Battle::from_state(estado).map_err(|e| format!("{e:?}"))?;
    let (yo, el) = (b.joint_choices(0), b.joint_choices(1));
    if yo.is_empty() || el.is_empty() || yo == [[Choice::Pass; ACTIVE]] {
        return Err("no tiene nada que elegir".into());
    }
    let mut r = Rng::from_words([k, 77, 1999, 5]);
    let mut jugadas = 0u32;

    // Primera vuelta: todas contra todas, mirando solo cómo queda el turno siguiente
    let salto = (yo.len() * el.len()).div_ceil(9000);
    let mut t = vec![vec![f64::NAN; el.len()]; yo.len()];
    for i in 0..yo.len() {
        for j in 0..el.len() {
            if (i * 7 + j) % salto == 0 {
                t[i][j] = jugar(&b, [yo[i], el[j]], 1, &mut r).unwrap_or(0.5);
                jugadas += 1;
            }
        }
        let vistos: Vec<f64> = t[i].iter().copied().filter(|x| !x.is_nan()).collect();
        let media = vistos.iter().sum::<f64>() / vistos.len().max(1) as f64;
        t[i].iter_mut().filter(|x| x.is_nan()).for_each(|x| *x = media);
    }
    let (f, c) = equilibrio(&t);
    let da_f = t.iter().map(|fila| fila.iter().zip(&c).map(|(x, y)| x * y).sum()).collect();
    let da_c = (0..el.len()).map(|j| -(0..yo.len()).map(|i| t[i][j] * f[i]).sum::<f64>()).collect();
    let (fi, co) = (mejores(da_f, &f, QUEDAN), mejores(da_c, &c, QUEDAN));

    // Segunda vuelta: las que quedan, jugadas hasta el final, tantas veces como dé el tiempo
    let mut suma = vec![vec![0.0f64; co.len()]; fi.len()];
    let mut veces = 0.0;
    while veces < 8.0 || (Instant::now() < hasta && veces < 400.0) {
        for (a, &i) in fi.iter().enumerate() {
            for (d, &j) in co.iter().enumerate() {
                suma[a][d] += jugar(&b, [yo[i], el[j]], 12, &mut r).unwrap_or(0.5);
                jugadas += 1;
            }
        }
        veces += 1.0;
    }
    suma.iter_mut().flatten().for_each(|x| *x /= veces);
    let (f, c) = equilibrio(&suma);
    let mut sale = Vec::new();
    for (a, &i) in fi.iter().enumerate() {
        let peor = (0..co.len()).min_by(|&x, &y| suma[a][x].total_cmp(&suma[a][y])).unwrap();
        let gana = suma[a].iter().zip(&c).map(|(x, y)| x * y).sum();
        sale.push(Linea { lado: 0, jugada: nombre(&b, 0, yo[i]), gana, uso: f[a], teme: nombre(&b, 1, el[co[peor]]) });
    }
    for (d, &j) in co.iter().enumerate() {
        let gana = 1.0 - (0..fi.len()).map(|a| suma[a][d] * f[a]).sum::<f64>();
        sale.push(Linea { lado: 1, jugada: nombre(&b, 1, el[j]), gana, uso: c[d], teme: String::new() });
    }
    Ok((sale, jugadas))
}

fn main() {
    let mut texto = String::new();
    std::io::stdin().read_to_string(&mut texto).expect("sin datos");
    let segundos: f64 = std::env::args().nth(1).and_then(|x| x.parse().ok()).unwrap_or(1.2);
    let mundos = leer(&texto);
    let hasta = Instant::now() + Duration::from_secs_f64(segundos);
    std::panic::set_hook(Box::new(|_| {}));
    let hechos: Vec<Result<(Vec<Linea>, u32), String>> = std::thread::scope(|s| {
        let hilos: Vec<_> = mundos.iter().enumerate().map(|(k, m)| s.spawn(move || pensar(m, k as u16, hasta))).collect();
        hilos.into_iter().map(|h| h.join().unwrap_or_else(|_| Err("se cayó".into()))).collect()
    });
    let (mut juntas, mut bien, mut jugadas) = (BTreeMap::<(usize, String), (f64, f64, f64, String, f64)>::new(), 0.0, 0);
    for h in hechos {
        match h {
            Ok((lineas, n)) => {
                bien += 1.0;
                jugadas += n;
                for l in lineas {
                    let x = juntas.entry((l.lado, l.jugada)).or_insert((0.0, 0.0, 0.0, String::new(), 2.0));
                    x.0 += l.gana;
                    x.1 += l.uso;
                    x.2 += 1.0;
                    if l.gana < x.4 {
                        (x.3, x.4) = (l.teme, l.gana);
                    }
                }
            }
            Err(e) => eprintln!("{e}"),
        }
    }
    if bien == 0.0 {
        std::process::exit(1);
    }
    println!("mundos\t{bien}\t{jugadas}");
    let mut todas: Vec<_> = juntas.into_iter().collect();
    todas.sort_by(|a, b| a.0.0.cmp(&b.0.0).then(b.1.1.total_cmp(&a.1.1)).then((b.1.0 / b.1.2).total_cmp(&(a.1.0 / a.1.2))));
    let mut van = [0; 2];
    for ((lado, jugada), (gana, uso, n, teme, _)) in todas {
        van[lado] += 1;
        if van[lado] <= 6 {
            println!("{}\t{:.0}\t{:.0}\t{jugada}\t{teme}", ["yo", "rival"][lado], 100.0 * gana / n, 100.0 * uso / bien);
        }
    }
}
