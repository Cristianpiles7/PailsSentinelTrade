//+------------------------------------------------------------------+
//| PST_DiaTendencia_XAUUSD_H1.mq5
//| Estrategia: dia de tendencia (a media tarde, a favor del extremo del rango del dia)
//| Simbolo XAUUSD | TF H1 | magic 102400 | version 1.0
//| Un fichero = un despliegue: este EA solo arranca en ese simbolo y TF.
//| Control desde la app: MT5/Include/PST_Control.mqh. Catalogo: MT5/CATALOGO_EAS.md
//|
//| Origen: Laboratorio (Laboratorio/eas/LAB_DiaTendencia.mq5), hipotesis
//| noche_dia_tendencia_h1_metales_xauusd_h1_v1, APTA PARA DEMO el 2026-12-11 (tanda nocturna,
//| modo fijo: parametros de fabrica, sin optimizar; sin examen del periodo reservado):
//|  - criba de 7 metales en H1: XAUUSD PF 1,36, 258 ops;
//|  - walk-forward 6 ventanas 12/3 meses con los MISMOS parametros: eficiencia 85 %, 5/6;
//|  - ticks reales +1 045 EUR PF 1,35 (258 ops); spread x2 +581 EUR; Monte Carlo DD95 4,9 %.
//| Sensibilidad (extremo 0,10 / 0,20): robusta. Cartera "nucleo" elegida por el usuario.
//| Misma logica que PST_DiaTendencia_ETHUSD_M15 pero en velas H1 (la decision de las 18 h
//| usa el cierre de la vela de las 17 h).
//| La logica de entrada/salida es la MISMA que la del EA de laboratorio; aqui se anaden
//| el control de la app, los limites de cuenta FTMO y de cartera, y que no repita
//| operacion el mismo dia tras un reinicio del terminal.
//|
//| Logica (hora de SERVIDOR FTMO):
//|  - En la primera vela H1 de las InpHora (18:00), si el rango del dia (vela D1 en curso)
//|    es >= InpRangoMinAtr x ATR(14) diario y el cierre de la vela anterior esta en el
//|    InpExtremo superior del rango -> compra; en el inferior -> vende. Una decision al dia.
//|  - Stop InpStopAtr x ATR diario; sin objetivo; cierre a InpSalida (22:45).
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade"
#property version   "1.01"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>
#include <PST_V2\PST_Logger.mqh>
#include <PST_V2\PST_OptExport.mqh>
#include <PST_V2\PST_Control.mqh>

#define PST_DESPLIEGUE_SIMBOLO "XAUUSD"
#define PST_DESPLIEGUE_TF      PERIOD_H1
#define PST_EA_VERSION         "1.0"

//--------------------------------------------------------------- inputs
input string   EA_Name             = "PST_DiaTendencia_XAUUSD_H1";
input int      InpMagicNumber      = 102400;

input group    "--- Estrategia: dia de tendencia (hora de servidor) ---"
input int      InpHora             = 18;    // hora de la decision
input double   InpExtremo          = 0.15;  // fraccion del rango del dia que cuenta como extremo
input double   InpRangoMinAtr      = 0.8;   // rango del dia minimo, en ATR diario
input double   InpStopAtr          = 0.4;   // stop en ATR diario
input int      InpSalida           = 2245;  // cierre forzado (hh*100+mm)

input group    "--- Gestion de riesgo ---"
input double   InpRiskPercent          = 0.5;   // % del balance por operacion (embudo: 0,5; x multiplicador de la app)
input double   InpMaxDailyDrawdownPct  = 4.0;   // circuit breaker diario (%)

input group    "--- Gestion de riesgo de cartera (docs/politica-de-riesgo.md) ---"
input double   InpMaxPortfolioRiskPercent = 4.0;   // riesgo abierto maximo, TODA la cartera (%)
input string   InpCorrelationGroup   = "";        // sin grupo medido para XAUUSD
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

   if(InpHora < 0 || InpHora > 23 || InpSalida <= InpHora * 100 || InpExtremo <= 0 || InpExtremo >= 0.5 || InpStopAtr <= 0)
     {
      PST_Log(EA_Name, "ERROR: parametros incoherentes (hora < salida, 0 < extremo < 0,5, stop > 0).");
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

   PST_Log(EA_Name, StringFormat("Inicializado en %s %s. Magic=%d Decision %02d h, extremo %.2f, rango min %.1f ATR D1, stop %.1f ATR D1, salida %04d, riesgo %.2f%%",
           _Symbol, EnumToString(PERIOD_CURRENT), InpMagicNumber, InpHora, InpExtremo, InpRangoMinAtr,
           InpStopAtr, InpSalida, InpRiskPercent));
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
   int hm = dt.hour * 100 + dt.min;
   datetime hoy = t - (dt.hour * 3600 + dt.min * 60 + dt.sec);

   // Posicion abierta: solo se vigila el cierre forzado (el stop va en la orden)
   if(PST_SelectMyPosition(_Symbol, InpMagicNumber))
     {
      if(hm >= InpSalida)
        {
         double price = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY) ? SymbolInfoDouble(_Symbol, SYMBOL_BID)
                                                                                   : SymbolInfoDouble(_Symbol, SYMBOL_ASK);
         if(PST_CloseMyPosition(trade, _Symbol, InpMagicNumber))
            PST_LogTrade(EA_Name, "CLOSE", _Symbol, 0, price, 0, 0, "cierre forzado de la tarde");
         else
            PST_Log(EA_Name, "ERROR al cerrar posicion: " + IntegerToString(trade.ResultRetcode()));
        }
      return;
     }

   if(dt.hour != InpHora || diaOperado == dt.day_of_year)
      return;
   diaOperado = dt.day_of_year;         // una sola decision al dia, en la primera vela de InpHora
   if(YaOperoHoy(hoy))
      return;

   double hi = iHigh(_Symbol, PERIOD_D1, 0), lo = iLow(_Symbol, PERIOD_D1, 0);
   double c1 = iClose(_Symbol, PERIOD_CURRENT, 1);
   double atr[];
   if(CopyBuffer(handleAtrD1, 0, 1, 1, atr) < 1 || atr[0] <= 0)
      return;
   double rango = hi - lo;
   if(rango < InpRangoMinAtr * atr[0])
      return;
   double pos = (c1 - lo) / rango;
   bool wantLong = pos >= 1.0 - InpExtremo, wantShort = pos <= InpExtremo;
   if(!wantLong && !wantShort)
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
   double dist = InpStopAtr * atr[0];
   double lots = PST_CalcLotByRisk(_Symbol, PST_RiesgoEfectivo(InpRiskPercent), dist / point);
   if(lots <= 0)
     {
      PST_Log(EA_Name, "Lotaje calculado invalido (0). No se abre operacion.");
      return;
     }

   if(wantLong)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      if(!PST_CheckMarginOk(_Symbol, ORDER_TYPE_BUY, lots))
        {
         PST_Log(EA_Name, "Margen insuficiente para compra de " + DoubleToString(lots, 2) + " lotes.");
         return;
        }
      double sl = NormalizeDouble(ask - dist, digits);
      if(trade.Buy(lots, _Symbol, ask, sl, 0, EA_Name))
         PST_LogTrade(EA_Name, "OPEN_BUY", _Symbol, lots, ask, sl, 0, "dia de tendencia al alza");
      else
         PST_Log(EA_Name, "ERROR al abrir compra: " + IntegerToString(trade.ResultRetcode()));
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      if(!PST_CheckMarginOk(_Symbol, ORDER_TYPE_SELL, lots))
        {
         PST_Log(EA_Name, "Margen insuficiente para venta de " + DoubleToString(lots, 2) + " lotes.");
         return;
        }
      double sl = NormalizeDouble(bid + dist, digits);
      if(trade.Sell(lots, _Symbol, bid, sl, 0, EA_Name))
         PST_LogTrade(EA_Name, "OPEN_SELL", _Symbol, lots, bid, sl, 0, "dia de tendencia a la baja");
      else
         PST_Log(EA_Name, "ERROR al abrir venta: " + IntegerToString(trade.ResultRetcode()));
     }
  }

//+------------------------------------------------------------------+
double OnTester()
  {
   string fileName = StringFormat("PST_V2_OptResults\\%s_%s_%s.csv",
                                   EA_Name, _Symbol, EnumToString((ENUM_TIMEFRAMES)_Period));
   string header = "Hora;Extremo;RangoMinAtr;StopAtr;NetProfit;ProfitFactor;Trades;Sharpe;MaxDDPercent;ExpectedPayoff";
   string line = StringFormat("%d;%.2f;%.2f;%.2f;%.2f;%.3f;%d;%.3f;%.2f;%.2f",
                 InpHora, InpExtremo, InpRangoMinAtr, InpStopAtr,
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
