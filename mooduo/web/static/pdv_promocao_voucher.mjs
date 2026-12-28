// Verificador privado do formato v1; não importado pelo caixa nem service worker.
// A chave vem de configuração confiável do aplicativo, nunca do candidato.
// O instante de referência é fornecido pelo futuro mecanismo de relógio
// confiável; este módulo NÃO considera Date.now() ou horário do navegador prova.
const DOMAIN = new TextEncoder().encode("mooduo:pdv:offline:cota:v1\0");
const HEX64 = /^[0-9a-f]{64}$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const MONEY = /^[1-9][0-9]{0,15}$/;
const POSITIVE = /^(?:[1-9][0-9]*(?:\.[0-9]*[1-9])?|0\.[0-9]*[1-9])$/;
const INSTANT = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}\+00:00$/;
const ids = ["empresa", "uso", "caixa", "sessao", "venda", "uuid_local", "forma"];
const keys = [...ids, "v", "impressao", "chave_sha256", "ledger_sha256", "inicio", "fim",
    "bruto_centavos", "liquido_centavos", "linhas", "permite_cobrar_offline"].sort().join(",");
const linekeys = ["id", "produto", "quantidade", "preco_unitario", "bruto_centavos", "liquido_centavos"].sort().join(",");
function bytes(hex, max) {
    if (typeof hex !== "string" || hex.length === 0 || hex.length % 2 || hex.length > max * 2
        || /[^0-9a-f]/.test(hex)) throw new Error("Candidato offline inválido.");
    return Uint8Array.from(hex.match(/../g), s => parseInt(s, 16));
}
function hex(b) { return Array.from(new Uint8Array(b), x => x.toString(16).padStart(2, "0")).join(""); }
function validDate(s) {
    if (typeof s !== "string" || !INSTANT.test(s) || !Number.isFinite(Date.parse(s))) return false;
    return new Date(Date.parse(s)).toISOString() === s.slice(0, 23) + "Z";
}
function eqLine(a, b) {
    return b && ["id", "produto", "quantidade", "preco_unitario", "bruto_centavos", "liquido_centavos"]
        .every(k => a[k] === b[k]);
}
export async function verificarCandidato(crypto, chavePublica, envelope, esperado, instanteReferencia) {
    const payload = bytes(envelope.payload, 524288);
    const sig = bytes(envelope.assinatura, 64);
    const pub = bytes(chavePublica, 32);
    if (pub.byteLength !== 32 || sig.byteLength !== 64 || !crypto?.subtle) throw new Error("Chave offline indisponível.");
    const key = await crypto.subtle.importKey("raw", pub, {name: "Ed25519"}, false, ["verify"]);
    const msg = new Uint8Array(DOMAIN.length + payload.length);
    msg.set(DOMAIN); msg.set(payload, DOMAIN.length);
    if (!await crypto.subtle.verify("Ed25519", key, sig, msg)) throw new Error("Assinatura offline inválida.");
    const r = JSON.parse(new TextDecoder("utf-8", {fatal: true}).decode(payload));
    if (!r || Object.keys(r).sort().join(",") !== keys || r.v !== 1 || r.permite_cobrar_offline !== false
        || !HEX64.test(r.impressao) || !HEX64.test(r.ledger_sha256)
        || r.chave_sha256 !== hex(await crypto.subtle.digest("SHA-256", pub))
        || !ids.every(k => typeof r[k] === "string" && UUID.test(r[k]) && esperado[k] === r[k])
        || esperado.impressao !== r.impressao || envelope.uso_id !== r.uso
        || !validDate(r.inicio) || !validDate(r.fim) || !validDate(instanteReferencia)
        || r.fim <= r.inicio || Date.parse(r.fim) - Date.parse(r.inicio) > 1800000
        || !(r.inicio <= instanteReferencia && instanteReferencia < r.fim)
        || !Array.isArray(r.linhas) || !Array.isArray(esperado.linhas) || r.linhas.length < 1
        || r.linhas.length > 500 || r.linhas.length !== esperado.linhas.length
        || !MONEY.test(r.bruto_centavos) || !MONEY.test(r.liquido_centavos)
        || r.liquido_centavos !== esperado.liquido_centavos || r.bruto_centavos !== esperado.bruto_centavos) {
        throw new Error("Identidade, cesta ou vigência offline divergente.");
    }
    let bruto = 0n, liquido = 0n;
    const vistos = new Set();
    for (const [i, l] of r.linhas.entries()) {
        if (!l || Object.keys(l).sort().join(",") !== linekeys || !UUID.test(l.id) || !UUID.test(l.produto)
            || vistos.has(l.id) || !POSITIVE.test(l.quantidade) || !POSITIVE.test(l.preco_unitario)
            || !MONEY.test(l.bruto_centavos) || !MONEY.test(l.liquido_centavos)
            || BigInt(l.liquido_centavos) > BigInt(l.bruto_centavos) || !eqLine(l, esperado.linhas[i])) {
            throw new Error("Item offline divergente.");
        }
        vistos.add(l.id);
        bruto += BigInt(l.bruto_centavos); liquido += BigInt(l.liquido_centavos);
    }
    if (bruto !== BigInt(r.bruto_centavos) || liquido !== BigInt(r.liquido_centavos) || bruto <= liquido) {
        throw new Error("Totais offline divergentes.");
    }
    return Object.freeze({assinatura_verificada: true, uso: r.uso, fim: r.fim, permite_cobrar_offline: false});
}
