"""Fabricantes, marcas e modelos de veículo que já vêm cadastrados (o que mais roda nas oficinas do Brasil).

A carga acontece uma vez por empresa, na primeira vez que alguma tela de veículo é aberta, e só se a empresa
ainda não tem nenhum fabricante: quem apagou ou editou não vê o cadastro voltar."""

from __future__ import annotations

from mooduo.orm import Filter

# fabricante → marca → modelos
PADRAO: dict[str, dict[str, list[str]]] = {
    "Volkswagen": {
        "Volkswagen": ["Gol", "Voyage", "Fox", "Polo", "Virtus", "T-Cross", "Nivus", "Saveiro", "Amarok", "Jetta", "Tiguan", "Up!",
                        "Golf", "Passat", "Kombi", "Taos", "Fusca"],
        "Audi": ["A3", "A4", "Q3", "Q5"],
    },
    "Volkswagen Caminhões e Ônibus": {
        "VW Caminhões": ["Delivery", "Constellation", "Meteor", "Volksbus"],
        "MAN": ["TGX", "TGS"],
    },
    "Stellantis": {
        "Fiat": ["Uno", "Palio", "Siena", "Strada", "Toro", "Mobi", "Argo", "Cronos", "Pulse", "Fastback", "Fiorino", "Doblò", "Ducato",
                  "Punto", "Idea", "Bravo", "Linea"],
        "Peugeot": ["208", "2008", "206", "207", "307", "308", "3008", "Partner", "Expert"],
        "Citroën": ["C3", "C4 Cactus", "C4 Lounge", "Aircross", "Jumpy", "Berlingo"],
        "Jeep": ["Renegade", "Compass", "Commander", "Wrangler", "Grand Cherokee"],
        "RAM": ["1500", "2500", "Rampage"],
    },
    "General Motors": {
        "Chevrolet": ["Onix", "Onix Plus", "Prisma", "Celta", "Corsa", "Classic", "Cobalt", "Spin", "Tracker", "Equinox", "Montana", "S10",
                       "Cruze", "Agile", "Meriva", "Astra", "Vectra", "Zafira", "Captiva", "Trailblazer", "Silverado", "Blazer", "Kadett"],
    },
    "Ford": {
        "Ford": ["Ka", "Fiesta", "Focus", "EcoSport", "Fusion", "Ranger", "Territory", "Bronco", "Maverick", "Transit", "Escort", "Edge",
                  "Cargo"],
    },
    "Toyota": {
        "Toyota": ["Corolla", "Corolla Cross", "Etios", "Yaris", "Hilux", "SW4", "RAV4", "Camry", "Prius", "Bandeirante"],
    },
    "Honda": {
        "Honda": ["Civic", "City", "Fit", "HR-V", "WR-V", "CR-V", "Accord", "ZR-V"],
        "Honda Motos": ["CG 160", "CG 125", "Biz", "Pop 110i", "PCX", "Bros", "XRE 300", "CB 300", "CB 500", "NXR 160", "Elite", "Sahara",
                         "Africa Twin", "Titan", "Fan"],
    },
    "Hyundai": {
        "Hyundai": ["HB20", "HB20S", "Creta", "Tucson", "ix35", "i30", "Santa Fe", "Azera", "HR", "Veloster"],
    },
    "Kia": {"Kia": ["Sportage", "Sorento", "Cerato", "Picanto", "Soul", "Stonic", "Carnival", "Bongo"]},
    "Renault": {
        "Renault": ["Kwid", "Sandero", "Logan", "Duster", "Oroch", "Captur", "Clio", "Megane", "Fluence", "Master", "Kangoo", "Stepway"],
    },
    "Nissan": {"Nissan": ["March", "Versa", "Kicks", "Sentra", "Frontier", "Tiida", "Livina", "Leaf"]},
    "Mitsubishi": {"Mitsubishi": ["L200 Triton", "Pajero", "ASX", "Outlander", "Eclipse Cross", "Lancer"]},
    "Suzuki": {
        "Suzuki": ["Jimny", "Vitara", "S-Cross", "Swift", "Grand Vitara"],
        "Suzuki Motos": ["GSX-S", "V-Strom", "Burgman", "Yes 125", "Intruder"],
    },
    "Yamaha": {"Yamaha": ["Factor 150", "Fazer 250", "Lander 250", "Crosser 150", "NMAX", "MT-03", "MT-07", "XTZ 150", "Neo", "Fluo", "Tenere"]},
    "Kawasaki": {"Kawasaki": ["Ninja 300", "Ninja 400", "Z400", "Z900", "Versys 650", "Vulcan S"]},
    "Harley-Davidson": {"Harley-Davidson": ["Sportster", "Street Glide", "Fat Boy", "Iron 883", "Pan America"]},
    "Dafra": {"Dafra": ["Apache", "Citycom", "Riva", "Horizon"]},
    "BMW": {"BMW": ["320i", "X1", "X3", "X5", "118i", "Série 3"], "BMW Motorrad": ["G 310 GS", "R 1250 GS", "F 850 GS"]},
    "Mercedes-Benz": {
        "Mercedes-Benz": ["Classe A", "Classe C", "GLA", "GLC", "Sprinter", "Accelo", "Atego", "Actros", "Axor", "Vito"],
    },
    "BYD": {"BYD": ["Dolphin", "Song Plus", "Seal", "Yuan Plus", "Han", "Tan"]},
    "GWM": {"GWM": ["Haval H6", "Ora 03", "Poer"]},
    "Chery": {"Caoa Chery": ["Tiggo 5X", "Tiggo 7", "Tiggo 8", "Arrizo 6", "iCar"]},
    "JAC": {"JAC": ["J3", "J5", "T40", "iEV40", "T8"]},
    "Volvo": {"Volvo": ["XC40", "XC60", "XC90", "S60", "V40"], "Volvo Caminhões": ["FH", "FM", "VM", "FMX"]},
    "Scania": {"Scania": ["R 450", "G 420", "P 320", "S 540", "R 500"]},
    "Iveco": {"Iveco": ["Daily", "Tector", "Stralis", "Hi-Way", "S-Way"]},
    "DAF": {"DAF": ["XF", "CF"]},
    "Jaguar Land Rover": {"Land Rover": ["Defender", "Discovery", "Evoque", "Range Rover"], "Jaguar": ["XE", "F-Pace"]},
    "Mini": {"Mini": ["Cooper", "Countryman"]},
}


def garantir_padroes(env) -> int:
    """Cria o cadastro padrão da empresa ativa se ela ainda não tem nenhum fabricante. Devolve quantos modelos criou."""
    if env.company_id is None:
        return 0
    F = env["svc.veiculo_fabricante"]
    if F.search_count(Filter.TRUE) > 0:
        return 0
    fabs = F.create_batch([{"nome": nome} for nome in PADRAO])
    fab_id = {f.nome: f.id for f in fabs}
    marcas = []
    for fab, ms in PADRAO.items():
        for marca in ms:
            marcas.append({"nome": marca, "fabricante_id": fab_id[fab]})
    marca_recs = env["svc.veiculo_marca"].create_batch(marcas)
    marca_id = {m.nome: m.id for m in marca_recs}
    modelos = []
    for fab, ms in PADRAO.items():
        for marca, mods in ms.items():
            for nome in dict.fromkeys(mods):
                modelos.append({"nome": nome, "marca_id": marca_id[marca], "fabricante_id": fab_id[fab]})
    # o mesmo nome de modelo pode existir em mais de uma marca (ex.: "Série 3"); o cadastro guarda um por nome
    vistos, unicos = set(), []
    for m in modelos:
        if m["nome"] not in vistos:
            vistos.add(m["nome"])
            unicos.append(m)
    env["svc.veiculo_modelo"].create_batch(unicos)
    return len(unicos)
