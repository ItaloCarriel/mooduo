"""Listas fechadas do cadastro de pessoas. O rótulo é o que o operador lê."""

UFS = [
    ("AC", "AC"), ("AL", "AL"), ("AM", "AM"), ("AP", "AP"), ("BA", "BA"), ("CE", "CE"), ("DF", "DF"),
    ("ES", "ES"), ("GO", "GO"), ("MA", "MA"), ("MG", "MG"), ("MS", "MS"), ("MT", "MT"), ("PA", "PA"),
    ("PB", "PB"), ("PE", "PE"), ("PI", "PI"), ("PR", "PR"), ("RJ", "RJ"), ("RN", "RN"), ("RO", "RO"),
    ("RR", "RR"), ("RS", "RS"), ("SC", "SC"), ("SE", "SE"), ("SP", "SP"), ("TO", "TO"),
]

TIPO_PESSOA = [("fisica", "Pessoa física"), ("juridica", "Pessoa jurídica")]

SEXO = [("feminino", "Feminino"), ("masculino", "Masculino"), ("outro", "Outro"),
        ("nao_informado", "Não informado")]

ESTADO_CIVIL = [("solteiro", "Solteiro"), ("casado", "Casado"), ("uniao_estavel", "União estável"),
                ("divorciado", "Divorciado"), ("viuvo", "Viúvo"), ("outro", "Outro")]

ENQUADRAMENTO = [("consumidor_final", "Consumidor final"), ("contribuinte_icms", "Contribuinte de ICMS"),
                 ("produtor_rural", "Produtor rural")]

TIPO_PRECO = [("varejo", "Varejo"), ("atacado", "Atacado")]

CONTEXTO_AVULSO = [("cupom", "Cupom"), ("posto", "Posto")]
