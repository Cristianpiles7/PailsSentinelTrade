//+------------------------------------------------------------------+
//| PST_Keltner_BTCUSD_D1.mq5
//| Estrategia: ruptura del canal de Keltner con stop arrastrado (seguimiento de tendencia)
//| Simbolo BTCUSD | TF D1 | magic 102300 | version 1.0
//| Un fichero = un despliegue: este EA solo arranca en ese simbolo y TF.
//| Control desde la app: MT5/Include/PST_Control.mqh. Catalogo: MT5/CATALOGO_EAS.md
//|
//| Origen: Laboratorio (Laboratorio/eas/LAB_KeltnerTendencia.mq5), hipotesis
//| noche_keltner_d1_btcusd_d1_v1, APTA PARA DEMO el 2026-12-11 (tanda nocturna, modo fijo:
//| parametros de fabrica, sin optimizar; sin examen del periodo reservado por regla del usuario):
//|  - criba de 32 simbolos (indices, metales, cripto) en D1: BTCUSD PF 2,41, 32 ops;
//|  - walk-forward 6 ventanas 12/3 meses con los MISMOS parametros: eficiencia 292 %, 4/6;
//|  - ticks reales +675 EUR PF 2,40 (32 ops, comisiones descontadas); Monte Carlo DD95 2,5 %.
//| Sensibilidad (parametro clave +-25 %): robusta. Cartera "nucleo" elegida por el usuario.
//| La logica de entrada/salida es la MISMA que la del EA de laboratorio; aqui se anaden
//| el control de la app y los limites de cuenta FTMO y de cartera.
//|
//| Logica (hora de SERVIDOR FTMO):
//|  - Al cerrar cada vela D1: si el cierre cruza por encima de EMA(20) + 2 ATR(20) -> compra;
//|    por debajo de EMA(20) - 2 ATR(20) -> vende. Stop inicial 3 ATR.
//|  - Gestion: stop arrastrado a 3 ATR del cierre (solo a favor); salida si el cierre
//|    vuelve al otro lado de la EMA(20). Sin objetivo.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>
#include <PST_V2\PST_Logger.mqh>
#include <PST_V2\PST_OptExport.mqh>
#include <PST_V2\PST_Control.mqh>

#define PST_DESPLIEGUE_SIMBOLO "BTCUSD"
#define PST_DESPLIEGUE_TF      PERIOD_D1
#define PST_EA_VERSION         "1.0"

//--------------------------------------------------------------- inputs
input string   EA_Name             = "PST_Keltner_BTCUSD_D1";
input int      InpMagicNumber      = 102300;

input group    "--- Estrategia: ruptura del canal de Keltner ---"
input int      InpEmaPeriod        = 20;    // media central del canal
input int      InpAtrPeriod        = 20;
input double   InpBandMult         = 2.0;   // anchura del canal en ATR
input double   InpStopMult         = 3.0;   // stop inicial y arrastrado (chandelier) en ATR

input group    "--- Gestion de riesgo ---"
input double   InpRiskPercent          = 0.5;   // % del balance por operacion (embudo: 0,5; x multiplicador de la app)
input double   InpMaxDailyDrawdownPct  = 4.0;   // circuit breaker diario (%)

input group    "--- Gestion de riesgo de cartera (docs/politica-de-riesgo.md) ---"
input double   InpMaxPortfolioRiskPercent = 4.0;   // riesgo abierto maximo, TODA la cartera (%)
input string   InpCorrelationGroup   = "";        // sin grupo medido para BTCUSD
input double   InpMaxGroupRiskPercent  = 2.5;   // riesgo abierto maximo dentro del grupo (%)

input group    "--- Limites de cuenta FTMO (importe absoluto, docs/politica-de-riesgo.md) ---"
input double   InpAccountInitialBalance = 10000.0;  // balance INICIAL del reto FTMO, fijo -- no el balance de hoy
input double   InpMaxDailyLossAmount    = 500.0;    // perdida diaria maxima permitida (divisa de la cuenta)
input double   InpMaxTotalLossAmount    = 1000.0;   // perdida total maxima permitida desde InpAccountInitialBalance

//--------------------------------------------------------------- state
CTrade   trade;
datetime lastBarTime = 0;
double   dayStartBalance = 0;
datetime currentDay = 0;
string   g_correlationGroup[];
int      hEma, hAtr;

//+------------------------------------------------------------------+
int OnInit()
  {
   int ctl = PST_Control_Init(EA_Name, InpMagicNumber, PST_EA_VERSION,
                              PST_DESPLIEGUE_SIMBOLO, PST_DESPLIEGUE_TF);
   if(ctl != INIT_SUCCEEDED)
      return(ctl);

   if(!((InpEmaPeriod > 1 && InpAtrPeriod > 1 && InpBandMult > 0 && InpStopMult > 0)))
     {
      PST_Log(EA_Name, "ERROR: parametros incoherentes.");
      return(INIT_PARAMETERS_INCORRECT);
     }

   trade.SetExpertMagicNumber(InpMagicNumber);
   trade.SetTypeFillingBySymbol(_Symbol);
   hEma = iMA(_Symbol, PERIOD_CURRENT, InpEmaPeriod, 0, MODE_EMA, PRICE_CLOSE);
   hAtr = iATR(_Symbol, PERIOD_CURRENT, InpAtrPeriod);
   if(hEma == INVALID_HANDLE || hAtr == INVALID_HANDLE)
     {
      PST_Log(EA_Name, "ERROR: no se pudieron crear los indicadores en OnInit.");
      return(INIT_FAILED);
     }
   dayStartBalance = PST_CurrentBalance();
   currentDay = 0;
   PST_ParseCsvGroup(InpCorrelationGroup, g_correlationGroup);

   PST_Log(EA_Name, StringFormat("Inicializado en %s %s. Magic=%d riesgo %.2f%%",
           _Symbol, EnumToString(PERIOD_CURRENT), InpMagicNumber, InpRiskPercent));
   return(INIT_SUCCEEDED);
  }

//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   PST_Control_Deinit(reason);
   IndicatorRelease(hEma);
   IndicatorRelease(hAtr);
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
// Limites de cuenta (FTMO), de cartera y de grupo, e interruptor de la app
bool PuedeAbrir()
  {
   bool ddExceeded = PST_DailyDrawdownExceeded(InpMaxDailyDrawdownPct, dayStartBalance);
   bool dailyLossExceeded = PST_DailyLossExceeded(InpMaxDailyLossAmount, dayStartBalance);
   bool totalLossExceeded = PST_TotalLossExceeded(InpAccountInitialBalance, InpMaxTotalLossAmount);
   if(dailyLossExceeded)
      PST_Log(EA_Name, StringFormat("Circuit breaker: perdida diaria >= %.2f. No se abren operaciones hoy.", InpMaxDailyLossAmount));
   if(totalLossExceeded)
      PST_Log(EA_Name, StringFormat("Circuit breaker: perdida TOTAL de cuenta >= %.2f. No se abren mas operaciones.", InpMaxTotalLossAmount));
   if(ddExceeded || dailyLossExceeded || totalLossExceeded)
      return false;
   if(!PST_Control_PuedeAbrir())
      return false;
   if(!PST_PortfolioRiskOk(InpRiskPercent, InpMaxPortfolioRiskPercent))
     {
      PST_Log(EA_Name, StringFormat("Operacion bloqueada: riesgo de cartera ya al limite (max %.1f%%).", InpMaxPortfolioRiskPercent));
      return false;
     }
   if(PST_SymbolInArray(_Symbol, g_correlationGroup) &&
      !PST_GroupRiskOk(g_correlationGroup, InpRiskPercent, InpMaxGroupRiskPercent))
     {
      PST_Log(EA_Name, StringFormat("Operacion bloqueada: riesgo del grupo correlacionado ya al limite (max %.1f%%).", InpMaxGroupRiskPercent));
      return false;
     }
   return true;
  }

//+------------------------------------------------------------------+
// Lotes por riesgo para una distancia de stop en precio (0 si no se puede)
double Lotes(const double dist)
  {
   double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   if(point <= 0 || dist <= 0)
      return 0;
   double lots = PST_CalcLotByRisk(_Symbol, PST_RiesgoEfectivo(InpRiskPercent), dist / point);
   if(lots <= 0)
      PST_Log(EA_Name, "Lotaje calculado invalido (0). No se abre operacion.");
   return lots;
  }

//+------------------------------------------------------------------+
// Abre a mercado con stop a `dist` y objetivo a `objetivoDist` (0 = sin objetivo)
bool Abrir(const bool largo, const double dist, const double objetivoDist, const string motivo)
  {
   if(!PuedeAbrir())
      return false;
   double lots = Lotes(dist);
   if(lots <= 0)
      return false;
   int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   ENUM_ORDER_TYPE tipo = largo ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
   if(!PST_CheckMarginOk(_Symbol, tipo, lots))
     {
      PST_Log(EA_Name, "Margen insuficiente para " + DoubleToString(lots, 2) + " lotes.");
      return false;
     }
   if(largo)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      double sl = NormalizeDouble(ask - dist, digits);
      double tp = objetivoDist > 0 ? NormalizeDouble(ask + objetivoDist, digits) : 0;
      if(trade.Buy(lots, _Symbol, ask, sl, tp, EA_Name))
        { PST_LogTrade(EA_Name, "OPEN_BUY", _Symbol, lots, ask, sl, tp, motivo); return true; }
      PST_Log(EA_Name, "ERROR al abrir compra: " + IntegerToString(trade.ResultRetcode()));
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      double sl = NormalizeDouble(bid + dist, digits);
      double tp = objetivoDist > 0 ? NormalizeDouble(bid - objetivoDist, digits) : 0;
      if(trade.Sell(lots, _Symbol, bid, sl, tp, EA_Name))
        { PST_LogTrade(EA_Name, "OPEN_SELL", _Symbol, lots, bid, sl, tp, motivo); return true; }
      PST_Log(EA_Name, "ERROR al abrir venta: " + IntegerToString(trade.ResultRetcode()));
     }
   return false;
  }

//+------------------------------------------------------------------+
void Cerrar(const string motivo)
  {
   double price = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY) ? SymbolInfoDouble(_Symbol, SYMBOL_BID)
                                                                             : SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   if(PST_CloseMyPosition(trade, _Symbol, InpMagicNumber))
      PST_LogTrade(EA_Name, "CLOSE", _Symbol, 0, price, 0, 0, motivo);
   else
      PST_Log(EA_Name, "ERROR al cerrar posicion: " + IntegerToString(trade.ResultRetcode()));
  }

double Buffer(const int h, const int buffer, const int shift)
  {
   double b[];
   if(CopyBuffer(h, buffer, shift, 1, b) < 1)
      return EMPTY_VALUE;
   return b[0];
  }

//+------------------------------------------------------------------+
void OnTick()
  {
   UpdateDailyBalanceTracker();
   datetime t = iTime(_Symbol, PERIOD_CURRENT, 0);
   if(t == lastBarTime)
      return;
   lastBarTime = t;

   double ema1 = Buffer(hEma, 0, 1), ema2 = Buffer(hEma, 0, 2), atr1 = Buffer(hAtr, 0, 1), atr2 = Buffer(hAtr, 0, 2);
   if(ema1 == EMPTY_VALUE || ema2 == EMPTY_VALUE || atr1 == EMPTY_VALUE || atr2 == EMPTY_VALUE || atr1 <= 0)
      return;
   double c1 = iClose(_Symbol, PERIOD_CURRENT, 1), c2 = iClose(_Symbol, PERIOD_CURRENT, 2);
   int    digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double point  = SymbolInfoDouble(_Symbol, SYMBOL_POINT);

   if(PST_SelectMyPosition(_Symbol, InpMagicNumber))
     {
      long   tipo = PositionGetInteger(POSITION_TYPE);
      double sl   = PositionGetDouble(POSITION_SL);
      ulong  ticket = (ulong)PositionGetInteger(POSITION_TICKET);
      if((tipo == POSITION_TYPE_BUY && c1 < ema1) || (tipo == POSITION_TYPE_SELL && c1 > ema1))
        {
         Cerrar("cierre al otro lado de la EMA");
         return;
        }
      // stop arrastrado: solo se mueve a favor
      double nuevo = tipo == POSITION_TYPE_BUY ? NormalizeDouble(c1 - InpStopMult * atr1, digits)
                                                : NormalizeDouble(c1 + InpStopMult * atr1, digits);
      if((tipo == POSITION_TYPE_BUY && nuevo > sl + point) || (tipo == POSITION_TYPE_SELL && (sl == 0 || nuevo < sl - point)))
        {
         if(!trade.PositionModify(ticket, nuevo, 0))
            PST_Log(EA_Name, "ERROR al mover el stop: " + IntegerToString(trade.ResultRetcode()));
        }
      return;
     }

   bool largo = c1 > ema1 + InpBandMult * atr1 && c2 <= ema2 + InpBandMult * atr2;
   bool corto = c1 < ema1 - InpBandMult * atr1 && c2 >= ema2 - InpBandMult * atr2;
   if(!largo && !corto)
      return;
   Abrir(largo, InpStopMult * atr1, 0, largo ? "ruptura del canal al alza" : "ruptura del canal a la baja");
  }

//+------------------------------------------------------------------+
double OnTester()
  {
   string fileName = StringFormat("PST_V2_OptResults\\%s_%s_%s.csv",
                                   EA_Name, _Symbol, EnumToString((ENUM_TIMEFRAMES)_Period));
   string header = "NetProfit;ProfitFactor;Trades;Sharpe;MaxDDPercent;ExpectedPayoff";
   string line = StringFormat("%.2f;%.3f;%d;%.3f;%.2f;%.2f",
                 TesterStatistics(STAT_PROFIT),
                 TesterStatistics(STAT_PROFIT_FACTOR),
                 (int)TesterStatistics(STAT_TRADES),
                 TesterStatistics(STAT_SHARPE_RATIO),
                 TesterStatistics(STAT_EQUITY_DDREL_PERCENT),
                 TesterStatistics(STAT_EXPECTED_PAYOFF));
   PST_AppendOptCsv(fileName, header, line);
   return TesterStatistics(STAT_PROFIT_FACTOR);
  }
