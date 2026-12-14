# Incluído por scripts/test.sh, scripts/test_docker.sh e o Makefile (". scripts/_imagem_teste.sh").
# Exporta MOODUO_IMAGEM com uma tag própria dos testes (mooduo:teste-<pasta>), que o docker-compose.yml usa nos
# serviços app e cloud. Assim um "docker compose run --build" de teste nunca reescreve a imagem da produção
# (mooduo:dev ou mooduo:prod-*). Para escolher outra: MOODUO_IMAGEM=mooduo:teste-<tema>. Outra tag, para.
if [ -z "${MOODUO_IMAGEM:-}" ]; then
  _tema=$(basename "$(pwd)" | tr 'A-Z' 'a-z' | tr -c 'a-z0-9_.\n-' '-')
  MOODUO_IMAGEM="mooduo:teste-$_tema"
  unset _tema
fi
case "$MOODUO_IMAGEM" in
  mooduo:teste-?*) ;;
  *) echo "MOODUO_IMAGEM=$MOODUO_IMAGEM: os testes só usam tags mooduo:teste-<tema>, nunca a da produção." >&2
     exit 2 ;;
esac
export MOODUO_IMAGEM
echo "Imagem dos testes: $MOODUO_IMAGEM" >&2
