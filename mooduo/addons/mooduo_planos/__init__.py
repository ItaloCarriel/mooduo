"""Planos (mooduo_planos): catálogo versionado de planos da Mooduo, na base central (perfil ``mooduo_interno``).

Um plano tem código estável e versões. A versão publicada não muda (o banco recusa): preço, limites, módulos e campos
fiscais só mudam publicando uma versão nova, e a assinatura aponta para a versão contratada. Valores em centavos
inteiros (0 = grátis). Módulo sob demanda: não entra nas bases dos clientes.
"""
