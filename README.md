O Projeto Monitoria é uma solução de automação desenvolvida para garantir a disponibilidade contínua de serviços críticos do sistema AutoSystem, essenciais para a operação de vendas dos clientes.

A aplicação realiza o monitoramento automatizado dos serviços, atuando de forma preventiva e corretiva para evitar indisponibilidades.

⚙️ Funcionamento

O sistema opera seguindo o fluxo abaixo:

Conecta-se diretamente ao banco de dados do cliente
Verifica, em uma tabela específica, o status dos serviços monitorados
Caso um serviço não esteja em execução:
Encerra o processo via banco de dados para evitar duplicidade de PID
Acessa o diretório do sistema
Executa automaticamente o arquivo .exe do serviço
🚨 Notificações

Se o serviço permanecer inoperante após as tentativas de recuperação, o sistema:

Envia um e-mail de alerta
Informa o nome do posto (cliente)
Identifica qual serviço está indisponível
🛠️ Tecnologias utilizadas
Python 3.14
Tkinter (interface gráfica)
