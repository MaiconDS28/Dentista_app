# OdontoCare — Sistema de Agendamento Odontológico

Aplicação web completa em **Flask** para gestão de clínicas odontológicas, com agendamento online em tempo real, privacidade compatível com a LGPD, painel administrativo moderno e API REST autenticada.

## Principais Funcionalidades

### Para Pacientes
- **Página institucional moderna** com catálogo dinâmico de procedimentos (duração e valor estimado) e corpo clínico (especialidades e CRO).
- **Agendamento inteligente (`/agendar`)**: seletor interativo de horários livres consultados em tempo real (`/api/availability`), respeitando expediente, intervalo de almoço, sábados e disponibilidade individual de cada dentista.
- **Privacidade LGPD (`/consultar`)**: consulta protegida por **Código de Protocolo + E-mail** (nenhum dado pessoal de paciente é listado publicamente).
- **Comprovante, Calendário e Autoatendimento**: linha do tempo do status, download de arquivo `.ics` (Google Calendar / Outlook / Apple Calendar) e cancelamento online com antecedência configurável.

### Para a Clínica (`/admin`)
- **Dashboard com KPIs**: consultas de hoje, pendentes, confirmadas, concluídas e receita estimada do mês.
- **Filtros e busca rápida**: pesquise por nome, e-mail, telefone ou protocolo e filtre por período, status e profissional.
- **Gestão completa**: edição/reagendamento de consultas, anotações clínicas privadas, disparo de lembretes (e-mail/Twilio + link direto para WhatsApp Web) e exportação CSV protegida contra *CSV Formula Injection*.
- **Gestão de Equipe (`/admin/equipe`) e Procedimentos (`/admin/servicos`)**: cadastre e ative/desative dentistas e serviços.
- **Central de Segurança (`/admin/configuracoes`)**: troca de senha com validação de força e checklist de segurança/integrações.

## Segurança Implementada
- Proteção global contra **CSRF** (`Flask-WTF CSRFProtect`) inclusive em formulários administrativos e logout via `POST`.
- **Rate Limiting** (`Flask-Limiter`) em login, agendamento, consulta de protocolo e API.
- **Cabeçalhos HTTP de segurança** (`Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy` e `HSTS` em produção).
- **Sessão endurecida**: cookies `HttpOnly`, `SameSite=Lax`, `Secure` em produção e proteção contra *Open Redirect*.
- **API REST protegida**: endpoints administrativos exigem sessão autenticada ou token `Authorization: Bearer <API_ADMIN_TOKEN>` (comparação em tempo constante).
- **Exportação CSV segura**: sanitização contra injeção de fórmulas (`=`, `+`, `-`, `@`) com BOM UTF-8 para Excel.

## Como Executar Localmente

1. **Crie o ambiente virtual e instale as dependências:**
   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .\.venv\Scripts\Activate.ps1
   # Linux/macOS:
   # source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Configure as variáveis de ambiente:**
   Copie `.env.example` para `.env` e ajuste `SECRET_KEY`, `ADMIN_PASSWORD`, dados da clínica e credenciais opcionais de SMTP/Twilio.
   > **Importante:** Nunca versione o arquivo `.env` com credenciais reais. Se o `.env` já esteve rastreado no Git, remova-o do índice com `git rm --cached .env`.

3. **Inicie a aplicação:**
   ```bash
   python app.py
   ```
   Acesse `http://127.0.0.1:5000`.
   - Painel admin: `http://127.0.0.1:5000/login` (usuário padrão `admin`, senha definida em `ADMIN_PASSWORD` ou `Admin@2026` no primeiro acesso — altere em **Segurança**).

4. **Execute os testes automatizados:**
   ```bash
   pytest -v
   ```
