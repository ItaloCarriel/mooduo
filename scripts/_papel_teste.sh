# Incluído por scripts/test.sh, scripts/test_docker.sh e o Makefile (". scripts/_papel_teste.sh").
# Exporta MOODUO_TEST_DB_USER e MOODUO_TEST_DB_PASSWORD (do ambiente ou do .env) para o docker compose repassar ao
# container com "-e VAR", sem o valor na linha de comando. Sem eles, para: os testes não usam o papel de produção.
# No .env, as duas linhas no formato simples CHAVE=valor (aspas em volta são tiradas; sem comentário na mesma linha).
for _var in MOODUO_TEST_DB_USER MOODUO_TEST_DB_PASSWORD; do
  eval "_val=\${$_var:-}"
  if [ -z "$_val" ] && [ -f .env ]; then
    _val=$( (grep "^$_var=" .env || true) | tail -n 1 | cut -d= -f2- | tr -d '\r' | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/")
  fi
  if [ -z "$_val" ]; then
    echo "Defina $_var no .env (papel de teste, ex.: mooduo_test). Os testes não usam o papel de produção." >&2
    exit 2
  fi
  export "$_var=$_val"
done
unset _var _val
