// Laboratório de registro de candidatos. Não importado pelo PDV nem pelo SW.
// IndexedDB coordena abas do MESMO perfil/origem; não identifica um dispositivo,
// não protege contra scripts privilegiados, cópias/limpeza de armazenamento e
// não torna confiável o relógio local. Nenhuma operação autoriza cobrança.
import {verificarCandidato} from "./pdv_promocao_voucher.mjs";

const DB = "mooduo-pdv-promocao-candidato-v1"; // independente da fila de vendas
const STORE = "candidatos";
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const identity = ["empresa", "uso", "caixa", "sessao", "venda", "uuid_local", "forma"];

function abrir(factory) {
    return new Promise((resolve, reject) => {
        if (!factory) return reject(new Error("Registro offline indisponível."));
        const req = factory.open(DB, 1);
        let bloqueado = false;
        req.onblocked = () => {
            bloqueado = true;
            reject(new Error("Registro offline ocupado por outra versão."));
        };
        req.onupgradeneeded = () => {
            const s = req.result.createObjectStore(STORE, {keyPath: "uuid_local"});
            s.createIndex("uso", "uso", {unique: true});
            s.createIndex("venda_empresa", ["empresa", "venda"], {unique: true});
        };
        req.onerror = () => reject(req.error);
        req.onsuccess = () => {
            const db = req.result;
            if (bloqueado) return db.close();
            db.onversionchange = () => db.close();
            resolve(db);
        };
    });
}

function iguais(a, b) {
    return a && ["terminal", ...identity, "payload", "assinatura", "chave"].every(k => a[k] === b[k]);
}

function recibo(r, repetido) {
    return Object.freeze({uso: r.uso, uuid_local: r.uuid_local, estado: r.estado,
        repetido, permite_cobrar_offline: false});
}

// Todas as operações de escrita usam a mesma transação readwrite, inclusive
// a comparação de identidade. Só devolvemos resultado depois do oncomplete.
async function operar(factory, registro, iniciar) {
    const db = await abrir(factory);
    try {
        return await new Promise((resolve, reject) => {
            const tx = db.transaction(STORE, "readwrite", {durability: "strict"});
            let resultado, erro;
            const abortar = mensagem => {
                erro = new Error(mensagem);
                tx.abort();
            };
            tx.oncomplete = () => resolve(resultado);
            tx.onabort = () => reject(erro || tx.error || new Error("Registro offline não confirmado."));
            if (tx.durability !== "strict") {
                abortar("Persistência durável indisponível; candidato não liberado.");
                return;
            }
            const s = tx.objectStore(STORE);
            const req = s.get(registro.uuid_local);
            req.onsuccess = () => {
                const anterior = req.result;
                if (anterior === undefined) {
                    if (iniciar) return abortar("Candidato não registrado; requer conferência.");
                    // add, não put: índices impedem outro UUID para uso/venda.
                    s.add(registro);
                    resultado = recibo(registro, false);
                    return;
                }
                if (!iguais(anterior, registro)) return abortar("Registro offline divergente; requer conferência.");
                if (!["registrado", "em_reconciliacao"].includes(anterior.estado)) {
                    return abortar("Estado offline desconhecido; requer conferência.");
                }
                if (!iniciar) {
                    resultado = recibo(anterior, true);
                    return;
                }
                if (anterior.estado !== "registrado") {
                    return abortar("Tentativa já iniciada; requer reconciliação, não repetir.");
                }
                // Estado monotônico: nem falha nem reinício restauram registrado.
                // Isto reserva somente uma tentativa local de reconciliação.
                const proximo = {...anterior, estado: "em_reconciliacao"};
                s.put(proximo);
                resultado = recibo(proximo, false);
            };
        });
    } finally {
        db.close();
    }
}

async function preparar(crypto, chave, envelope, esperado, instante, terminal) {
    if (typeof terminal !== "string" || !UUID.test(terminal)) throw new Error("Terminal local inválido.");
    // Captura independente antes de await: objetos fornecidos pelo chamador
    // não podem trocar identidade/bytes enquanto a assinatura é verificada.
    const copia = {uso_id: envelope.uso_id, payload: envelope.payload, assinatura: envelope.assinatura};
    const contexto = structuredClone(esperado);
    await verificarCandidato(crypto, chave, copia, contexto, instante);
    return {terminal, ...Object.fromEntries(identity.map(k => [k, contexto[k]])),
        payload: copia.payload, assinatura: copia.assinatura, chave, estado: "registrado"};
}

export async function registrarCandidato(factory, crypto, chave, envelope, esperado, instante, terminal) {
    return operar(factory, await preparar(crypto, chave, envelope, esperado, instante, terminal), false);
}

export async function iniciarReconciliacao(factory, crypto, chave, envelope, esperado, instante, terminal) {
    return operar(factory, await preparar(crypto, chave, envelope, esperado, instante, terminal), true);
}
