//+------------------------------------------------------------------+
//| PST_RupturaAyer_USDJPY_M15.mq5
//| Estrategia: ruptura del maximo/minimo de ayer en la sesion europea
//| Simbolo USDJPY | TF M15 | magic 102200 | version 1.0
//| Un fichero = un despliegue: este EA solo arranca en ese simbolo y TF.
//| Control desde la app: MT5/Include/PST_Control.mqh. Catalogo: MT5/CATALOGO_EAS.md
//|
//| Origen: Laboratorio (Laboratorio/eas/LAB_NR7.mq5 con InpFiltroNR=false), hipotesis
//| fijo_ruptura_ayer_usdjpy_m15_v1, APTA PARA DEMO el 2026-12-10 (modo fijo: parametros
//| de fabrica, sin optimizar; sin examen del periodo reservado por regla del usuario):
//|  - criba de 34 simbolos: USDJPY +1 445 EUR, PF 1,26, por encima del p90 del azar;
//|  - walk-forward 6 ventanas 12/3 meses con los MISMOS parametros: eficiencia 284 %,
//|    4/6 trimestres positivos;
//|  - ticks reales +1 365 EUR PF 1,25 (628 ops, comisiones descontadas); spread x2
//|    +1 287 EUR; Monte Carlo DD95 6,0 % (deposito 10 000 EUR, riesgo 0,5 %).
//|  - correlacion diaria con PST_RupturaLondres_USDJPY_M15: 0,23.
//| La logica de entrada/salida es la MISMA que la del EA de laboratorio; aqui se anaden
//| el control de la app, los limites de cuenta FTMO y de cartera, y que no repita
//| operacion el mismo dia tras un reinicio del terminal.
//|
//| Logica (hora de SERVIDOR FTMO):
//|  - Entre InpHoraDesde e InpHoraHasta (10-15 h), el PRIMER cierre M15 por encima del
//|    maximo de ayer (D1) compra; por debajo del minimo, vende. Una operacion al dia.
//|  - Stop al otro lado del rango de ayer, con un minimo de InpStopMinAtr x ATR(14) D1;
//|    objetivo InpObjetivoR x riesgo; cierre a InpCierre (22 h): sin swap.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade"
#property version   "1.01"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>
#include <PST_V2\PST_Logger.mqh>
#include <PST_V2\PST_OptExport.mqh>
#include <PST_V2\PST_Control.mqh>

#define PST_DESPLIEGUE_SIMBOLO "USDJPY"
#define PST_DESPLIEGUE_TF      PERIOD_M15
#define PST_EA_VERSION         "1.0"

//--------------------------------------------------------------- inputs
input string   EA_Name             = "PST_RupturaAyer_USDJPY_M15";
input int      InpMagicNumber      = 102200;

input group    "--- Estrategia: ruptura del maximo/minimo de ayer (hora de servidor) ---"
input int      InpHoraDesde        = 10;    // desde esta hora puede entrar (incluida)
input int      InpHoraHasta        = 15;    // hasta esta hora (excluida)
input int      InpCierre           = 22;    // cierra lo abierto a esta hora
input double   InpObjetivoR        = 2.0;   // objetivo en multiplos del riesgo
input double   InpStopMinAtr       = 0.3;   // stop minimo en ATR diario

input group    "--- Gestion de riesgo ---"
input double   InpRiskPercent          = 0.5;   // % del balance por operacion (embudo: 0,5; x multiplicador de la app)
input double   InpMaxDailyDrawdownPct  = 4.0;   // circuit breaker diario (%)

input group    "--- Gestion de riesgo de cartera (docs/politica-de-riesgo.md) ---"
input double   InpMaxPortfolioRiskPercent = 4.0;   // riesgo abierto maximo, TODA la cartera (%)
input string   InpCorrelationGroup   = "";        // sin grupo medido (correlacion 0,23 con la ruptura de Londres)
input double   InpMaxGroupRiskPercent  = 2.5;   // riesgo abierto maximo dentro del grupo (%)

input group    "--- Limites de cuenta FTMO (importe absoluto, docs/politica-de-riesgo.md) ---"
input double   InpAccountInitialBalance = 10000.0;  // balance INICIAL del reto FTMO, fijo -- no el balance de hoy
input double   InpMaxDailyLossAmount    = 500.0;    // perdida diaria maxima permitida (divisa de la cuenta)
input double   InpMaxTotalLossAmount    = 1000.0;   // perdida total maxima permitida desde InpAccountInitialBalance

//--------------------------------------------------------------- state
CTrade   trade;
int      handleAtrD1;
datetime lastBarTime = 0;
int      diaOperado = -1;        // day_of_year del ultimo dia ya decidido
double   dayStartBalance = 0;
datetime currentDay = 0;
string   g_correlationGroup[];

//+------------------------------------------------------------------+
int OnInit()
  {
   int ctl = PST_Control_Init(EA_Name, InpMagicNumber, PST_EA_VERSION,
                              PST_DESPLIEGUE_SIMBOLO, PST_DESPLIEGUE_TF);
   if(ctl != INIT_SUCCEEDED)
      return(ctl);

   if(InpHoraHasta <= InpHoraDesde || InpCierre < InpHoraHasta || InpStopMinAtr < 0)
     {
      PST_Log(EA_Name, "ERROR: horas incoherentes (desde < hasta <= cierre) o stop minimo negativo.");
      return(INIT_PARAMETERS_INCORRECT);
     }

   trade.SetExpertMagicNumber(InpMagicNumber);
   trade.SetTypeFillingBySymbol(_Symbol);

   handleAtrD1 = iATR(_Symbol, PERIOD_D1, 14);
   if(handleAtrD1 == INVALID_HANDLE)
     {
      PST_Log(EA_Name, "ERROR: no se pudo crear el ATR diario en OnInit.");
      return(INIT_FAILED);
     }

   dayStartBalance = PST_CurrentBalance();
   currentDay = 0;
   PST_ParseCsvGroup(InpCorrelationGroup, g_correlationGroup);

   PST_Log(EA_Name, StringFormat("Inicializado en %s %s. Magic=%d Entrada %02d-%02d h, cierre %02d h, objetivo %.1f R, stop min %.1f ATR D1, riesgo %.2f%%",
           _Symbol, EnumToString(PERIOD_CURRENT), InpMagicNumber, InpHoraDesde, InpHoraHasta,
           InpCierre, InpObjetivoR, InpStopMinAtr, InpRiskPercent));
   return(INIT_SUCCEEDED);
  }

//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   PST_Control_Deinit(reason);
   IndicatorRelease(handleAtrD1);
  }

//+------------------------------------------------------------------+
void UpdateDailyBalanceTracker()
  {
   MqlDateTime dt;
   TimeToStruct(TimeCurrent(), dt);
   datetime dayKey = (datetime)(dt.year * 10000 + dt.mon * 100 + dt.day);
   if(dayKey != currentDay)
     {
      currentDay = dayKey;
      dayStartBalance = PST_CurrentBalance();
      PST_Log(EA_Name, StringFormat("Nuevo dia. dayStartBalance=%.2f", dayStartBalance));
     }
  }

//+------------------------------------------------------------------+
// Tras un reinicio del terminal la variable diaOperado se pierde: se mira el historial
// para no abrir una segunda operacion el mismo dia. (En el tester no hay reinicios.)
bool YaOperoHoy(const datetime hoy)
  {
   if(PST_Control_EnTester())
      return false;
   if(!HistorySelect(hoy, TimeCurrent()))
      return false;
   for(int i = HistoryDealsTotal() - 1; i >= 0; i--)
     {
      ulong d = HistoryDealGetTicket(i);
      if(d > 0 && HistoryDealGetString(d, DEAL_SYMBOL) == _Symbol &&
         HistoryDealGetInteger(d, DEAL_MAGIC) == InpMagicNumber &&
         HistoryDealGetInteger(d, DEAL_ENTRY) == DEAL_ENTRY_IN)
         return true;
     }
   return false;
  }

//+------------------------------------------------------------------+
void OnTick()
  {
   UpdateDailyBalanceTracker();

   datetime t = iTime(_Symbol, PERIOD_CURRENT, 0);
   if(t == lastBarTime)
      return;
   lastBarTime = t;

   MqlDateTime dt;
   TimeToStruct(t, dt);
   datetime hoy = t - (dt.hour * 3600 + dt.min * 60 + dt.sec);

   // Posicion abierta: solo se vigila el cierre forzado (stop y objetivo van en la orden)
   if(PST_SelectMyPosition(_Symbol, InpMagicNumber))
     {
      if(dt.hour >= InpCierre)
        {
         double price = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY) ? SymbolInfoDouble(_Symbol, SYMBOL_BID)
                                                                                   : SymbolInfoDouble(_Symbol, SYMBOL_ASK);
         if(PST_CloseMyPosition(trade, _Symbol, InpMagicNumber))
            PST_LogTrade(EA_Name, "CLOSE", _Symbol, 0, price, 0, 0, "cierre forzado de la sesion");
         else
            PST_Log(EA_Name, "ERROR al cerrar posicion: " + IntegerToString(trade.ResultRetcode()));
        }
      return;
     }

   if(diaOperado == dt.day_of_year || dt.hour < InpHoraDesde || dt.hour >= InpHoraHasta)
      return;
   if(YaOperoHoy(hoy))
     {
      diaOperado = dt.day_of_year;
      return;
     }

   MqlRates d[];
   ArraySetAsSeries(d, true);
   if(CopyRates(_Symbol, PERIOD_D1, 1, 1, d) < 1)
      return;
   double altoAyer = d[0].high, bajoAyer = d[0].low;
   double c1 = iClose(_Symbol, PERIOD_CURRENT, 1);
   bool wantLong = c1 > altoAyer, wantShort = c1 < bajoAyer;
   if(!wantLong && !wantShort)
      return;
   diaOperado = dt.day_of_year;         // la primera ruptura decide el dia, se opere o no

   double atr[];
   if(CopyBuffer(handleAtrD1, 0, 1, 1, atr) < 1 || atr[0] <= 0)
      return;

   // Limites de cuenta y de cartera, e interruptor de la app
   bool ddExceeded = PST_DailyDrawdownExceeded(InpMaxDailyDrawdownPct, dayStartBalance);
   bool dailyLossExceeded = PST_DailyLossExceeded(InpMaxDailyLossAmount, dayStartBalance);
   bool totalLossExceeded = PST_TotalLossExceeded(InpAccountInitialBalance, InpMaxTotalLossAmount);
   if(dailyLossExceeded)
      PST_Log(EA_Name, StringFormat("Circuit breaker: perdida diaria >= %.2f. No se abren operaciones hoy.", InpMaxDailyLossAmount));
   if(totalLossExceeded)
      PST_Log(EA_Name, StringFormat("Circuit breaker: perdida TOTAL de cuenta >= %.2f. No se abren mas operaciones.", InpMaxTotalLossAmount));
   if(ddExceeded || dailyLossExceeded || totalLossExceeded)
      return;
   if(!PST_Control_PuedeAbrir())
      return;
   if(!PST_PortfolioRiskOk(InpRiskPercent, InpMaxPortfolioRiskPercent))
     {
      PST_Log(EA_Name, StringFormat("Operacion bloqueada: riesgo de cartera ya al limite (max %.1f%%).", InpMaxPortfolioRiskPercent));
      return;
     }
   if(PST_SymbolInArray(_Symbol, g_correlationGroup) &&
      !PST_GroupRiskOk(g_correlationGroup, InpRiskPercent, InpMaxGroupRiskPercent))
     {
      PST_Log(EA_Name, StringFormat("Operacion bloqueada: riesgo del grupo correlacionado ya al limite (max %.1f%%).", InpMaxGroupRiskPercent));
      return;
     }

   int    digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double point  = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   if(point <= 0)
      return;

   if(wantLong)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      double dist = MathMax(ask - bajoAyer, InpStopMinAtr * atr[0]);
      double lots = PST_CalcLotByRisk(_Symbol, PST_RiesgoEfectivo(InpRiskPercent), dist / point);
      if(lots <= 0)
        {
         PST_Log(EA_Name, "Lotaje calculado invalido (0). No se abre operacion larga.");
         return;
        }
      if(!PST_CheckMarginOk(_Symbol, ORDER_TYPE_BUY, lots))
        {
         PST_Log(EA_Name, "Margen insuficiente para compra de " + DoubleToString(lots, 2) + " lotes.");
         return;
        }
      double sl = NormalizeDouble(ask - dist, digits);
      double tp = InpObjetivoR > 0 ? NormalizeDouble(ask + InpObjetivoR * dist, digits) : 0;
      if(trade.Buy(lots, _Symbol, ask, sl, tp, EA_Name))
         PST_LogTrade(EA_Name, "OPEN_BUY", _Symbol, lots, ask, sl, tp, "ruptura del maximo de ayer");
      else
         PST_Log(EA_Name, "ERROR al abrir compra: " + IntegerToString(trade.ResultRetcode()));
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      double dist = MathMax(altoAyer - bid, InpStopMinAtr * atr[0]);
      double lots = PST_CalcLotByRisk(_Symbol, PST_RiesgoEfectivo(InpRiskPercent), dist / point);
      if(lots <= 0)
        {
         PST_Log(EA_Name, "Lotaje calculado invalido (0). No se abre operacion corta.");
         return;
        }
      if(!PST_CheckMarginOk(_Symbol, ORDER_TYPE_SELL, lots))
        {
         PST_Log(EA_Name, "Margen insuficiente para venta de " + DoubleToString(lots, 2) + " lotes.");
         return;
        }
      double sl = NormalizeDouble(bid + dist, digits);
      double tp = InpObjetivoR > 0 ? NormalizeDouble(bid - InpObjetivoR * dist, digits) : 0;
      if(trade.Sell(lots, _Symbol, bid, sl, tp, EA_Name))
         PST_LogTrade(EA_Name, "OPEN_SELL", _Symbol, lots, bid, sl, tp, "ruptura del minimo de ayer");
      else
         PST_Log(EA_Name, "ERROR al abrir venta: " + IntegerToString(trade.ResultRetcode()));
     }
  }

//+------------------------------------------------------------------+
double OnTester()
  {
   string fileName = StringFormat("PST_V2_OptResults\\%s_%s_%s.csv",
                                   EA_Name, _Symbol, EnumToString((ENUM_TIMEFRAMES)_Period));
   string header = "HoraDesde;HoraHasta;ObjetivoR;StopMinAtr;NetProfit;ProfitFactor;Trades;Sharpe;MaxDDPercent;ExpectedPayoff";
   string line = StringFormat("%d;%d;%.2f;%.2f;%.2f;%.3f;%d;%.3f;%.2f;%.2f",
                 InpHoraDesde, InpHoraHasta, InpObjetivoR, InpStopMinAtr,
                 TesterStatistics(STAT_PROFIT),
                 TesterStatistics(STAT_PROFIT_FACTOR),
                 (int)TesterStatistics(STAT_TRADES),
                 TesterStatistics(STAT_SHARPE_RATIO),
                 TesterStatistics(STAT_EQUITY_DDREL_PERCENT),
                 TesterStatistics(STAT_EXPECTED_PAYOFF));
   PST_AppendOptCsv(fileName, header, line);
   return TesterStatistics(STAT_PROFIT_FACTOR);
  }

//+------------------------------------------------------------------+
// Latido, interruptores y cierre pedido desde la app (cada PST_CONTROL_SEG).
void OnTimer()
  {
   PST_Control_OnTimer(trade);
  }
