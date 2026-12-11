//+------------------------------------------------------------------+
//| PST_Compresion_XAUEUR_H4.mq5
//| Estrategia: ruptura tras compresion de volatilidad (Bollinger en minimo de ancho)
//| Simbolo XAUEUR | TF H4 | magic 102600 | version 1.0
//| Un fichero = un despliegue: este EA solo arranca en ese simbolo y TF.
//| Control desde la app: MT5/Include/PST_Control.mqh. Catalogo: MT5/CATALOGO_EAS.md
//|
//| Origen: Laboratorio (Laboratorio/eas/LAB_Compresion.mq5), hipotesis
//| noche_compresion_h4_cripto_xaueur_h4_v1, APTA PARA DEMO el 2026-12-11 (tanda nocturna, modo fijo:
//| parametros de fabrica, sin optimizar; sin examen del periodo reservado por regla del usuario):
//|  - criba de 16 cripto y metales en H4: XAUEUR PF 1,78, 35 ops;
//|  - walk-forward 6 ventanas 12/3 meses con los MISMOS parametros: eficiencia 192 %, 4/6;
//|  - ticks reales +809 EUR PF 1,79 (35 ops); Monte Carlo DD95 4,3 %.
//| Sensibilidad (parametro clave +-25 %): robusta. Cartera "nucleo" elegida por el usuario.
//| La logica de entrada/salida es la MISMA que la del EA de laboratorio; aqui se anaden
//| el control de la app y los limites de cuenta FTMO y de cartera.
//|
//| Logica (hora de SERVIDOR FTMO):
//|  - Compresion: ancho de Bollinger(20,2) de la vela cerrada <= minimo de las 100 anteriores x 1,05;
//|    queda armada 6 velas.
//|  - Armada y con la vela abriendo entre InpHoraDesde y InpHoraHasta: primer cierre fuera de
//|    las bandas -> a favor. Stop en la banda contraria (min 0,3 ATR D1), objetivo 2 R.
//|  - InpCierre: en H4 las velas abren a 0/4/8/12/16/20 h, asi que el cierre de las 22 h
//|    no llega a actuar (igual que en el laboratorio): sale por stop u objetivo.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>
#include <PST_V2\PST_Logger.mqh>
#include <PST_V2\PST_OptExport.mqh>
#include <PST_V2\PST_Control.mqh>

#define PST_DESPLIEGUE_SIMBOLO "XAUEUR"
#define PST_DESPLIEGUE_TF      PERIOD_H4
#define PST_EA_VERSION         "1.0"

//--------------------------------------------------------------- inputs
input string   EA_Name             = "PST_Compresion_XAUEUR_H4";
input int      InpMagicNumber      = 102600;

input group    "--- Estrategia: ruptura tras compresion de volatilidad ---"
input int      InpBbPeriodo        = 20;
input double   InpBbDesv           = 2.0;
input int      InpVentana          = 100;   // velas para buscar el minimo de ancho
input double   InpMargen           = 1.05;  // compresion si ancho <= minimo previo x margen
input int      InpArmadoVelas      = 6;     // velas que dura armada la compresion
input int      InpHoraDesde        = 9;     // hora de servidor desde la que se puede entrar
input int      InpHoraHasta        = 19;    // y hasta la que (excluida)
input int      InpCierre           = 22;    // cierre forzado (hora de apertura de vela)
input double   InpObjetivoR        = 2.0;

input group    "--- Gestion de riesgo ---"
input double   InpRiskPercent          = 0.5;   // % del balance por operacion (embudo: 0,5; x multiplicador de la app)
input double   InpMaxDailyDrawdownPct  = 4.0;   // circuit breaker diario (%)

input group    "--- Gestion de riesgo de cartera (docs/politica-de-riesgo.md) ---"
input double   InpMaxPortfolioRiskPercent = 4.0;   // riesgo abierto maximo, TODA la cartera (%)
input string   InpCorrelationGroup   = "";        // sin grupo medido para XAUEUR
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
int      hBb, hAtrD1;
int      armada = 0;

//+------------------------------------------------------------------+
int OnInit()
  {
   int ctl = PST_Control_Init(EA_Name, InpMagicNumber, PST_EA_VERSION,
                              PST_DESPLIEGUE_SIMBOLO, PST_DESPLIEGUE_TF);
   if(ctl != INIT_SUCCEEDED)
      return(ctl);

   if(!((InpVentana >= 10 && InpMargen > 0 && InpArmadoVelas > 0 && InpHoraDesde < InpHoraHasta)))
     {
      PST_Log(EA_Name, "ERROR: parametros incoherentes.");
      return(INIT_PARAMETERS_INCORRECT);
     }

   trade.SetExpertMagicNumber(InpMagicNumber);
   trade.SetTypeFillingBySymbol(_Symbol);
   hBb = iBands(_Symbol, PERIOD_CURRENT, InpBbPeriodo, 0, InpBbDesv, PRICE_CLOSE);
   hAtrD1 = iATR(_Symbol, PERIOD_D1, 14);
   if(hBb == INVALID_HANDLE || hAtrD1 == INVALID_HANDLE)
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
   IndicatorRelease(hBb);
   IndicatorRelease(hAtrD1);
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
   MqlDateTime dt;
   TimeToStruct(t, dt);

   if(PST_SelectMyPosition(_Symbol, InpMagicNumber))
     {
      if(dt.hour >= InpCierre)
         Cerrar("cierre forzado");
      return;
     }

   int n = InpVentana + 2;
   double sup[], inf[];
   ArraySetAsSeries(sup, true);
   ArraySetAsSeries(inf, true);
   if(CopyBuffer(hBb, 1, 0, n, sup) < n || CopyBuffer(hBb, 2, 0, n, inf) < n)
      return;
   double anchoAhora = sup[1] - inf[1];
   double minPrevio = DBL_MAX;
   for(int i = 2; i < n; i++)
      minPrevio = MathMin(minPrevio, sup[i] - inf[i]);
   if(anchoAhora <= minPrevio * InpMargen)
      armada = InpArmadoVelas;
   else if(armada > 0)
      armada--;

   if(armada <= 0 || dt.hour < InpHoraDesde || dt.hour >= InpHoraHasta)
      return;
   double c1 = iClose(_Symbol, PERIOD_CURRENT, 1);
   bool largo = c1 > sup[1], corto = c1 < inf[1];
   if(!largo && !corto)
      return;
   armada = 0;

   double atr = Buffer(hAtrD1, 0, 1);
   if(atr == EMPTY_VALUE || atr <= 0)
      return;
   double dist = largo ? MathMax(SymbolInfoDouble(_Symbol, SYMBOL_ASK) - inf[1], 0.3 * atr)
                       : MathMax(sup[1] - SymbolInfoDouble(_Symbol, SYMBOL_BID), 0.3 * atr);
   Abrir(largo, dist, InpObjetivoR > 0 ? InpObjetivoR * dist : 0,
         largo ? "ruptura al alza tras compresion" : "ruptura a la baja tras compresion");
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
