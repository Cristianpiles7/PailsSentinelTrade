//+------------------------------------------------------------------+
//| PST_RupturaAsiatica_GBPUSD_M15.mq5
//| Estrategia: ruptura del rango asiatico en la apertura de Londres
//| Simbolo GBPUSD | TF M15 | magic 101903 | version 1.0
//| Un fichero = un despliegue: este EA solo arranca en ese simbolo y TF.
//| Control desde la app: MT5/Include/PST_Control.mqh. Catalogo: MT5/CATALOGO_EAS.md
//|
//| Origen: Laboratorio (Laboratorio/eas/LAB_RupturaSesion.mq5), hipotesis
//| ruptura_sesion_gbpusd_m15_v2_r035, APROBADA en el embudo el 2026-12-09:
//|  - criba de cesta: por encima del percentil 90 del azar H1 en 9 de 13 pares;
//|  - meseta estable en (ultima entrada 12, objetivo 2,5 R, rango max 1,4 ATR D1);
//|  - walk-forward 6 ventanas 12/3 meses: eficiencia 53 %, 4/6 positivas, +501 EUR OOS;
//|  - ticks reales +661 EUR PF 1,09; spread x2 +536 EUR; Monte Carlo DD95 9,2 %;
//|  - examen en el periodo reservado (2026-09-01..2026-12-09, ticks reales):
//|    +217 EUR, PF 1,51, 39 ops, DD 1,5 % (deposito 10 000 EUR, riesgo 0,35 %).
//|  - unico fallo aceptado por el usuario: PF 1,04 de la criba con parametros de fabrica.
//| La logica de entrada/salida es la MISMA que la del EA de laboratorio; aqui se anaden
//| el control de la app, los limites de cuenta FTMO y de cartera, y que no repita
//| operacion el mismo dia tras un reinicio del terminal.
//|
//| Logica (horas de SERVIDOR FTMO, GMT+2/+3: 10:00 servidor = 08:00 Londres todo el ano):
//|  - Rango de las velas M15 de InpRangoDesde a InpRangoHasta (02:00-10:00).
//|  - Si el rango esta entre InpRangoMinAtr e InpRangoMaxAtr veces el ATR(14) diario,
//|    entra con el PRIMER cierre M15 fuera del rango, hasta InpUltimaEntrada (12:00).
//|  - Stop al otro lado del rango; objetivo a InpObjetivoR veces el riesgo.
//|  - Una operacion al dia como mucho. Cierra lo abierto a InpCierre (22:00): sin swap.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>
#include <PST_V2\PST_Logger.mqh>
#include <PST_V2\PST_OptExport.mqh>
#include <PST_V2\PST_Control.mqh>

#define PST_DESPLIEGUE_SIMBOLO "GBPUSD"
#define PST_DESPLIEGUE_TF      PERIOD_M15
#define PST_EA_VERSION         "1.0"

//--------------------------------------------------------------- inputs
input string   EA_Name             = "PST_RupturaAsiatica_GBPUSD_M15";
input int      InpMagicNumber      = 101903;

input group    "--- Estrategia: ruptura del rango asiatico (hora de servidor) ---"
input int      InpRangoDesde       = 2;     // inicio del rango (incluida)
input int      InpRangoHasta       = 10;    // fin del rango (excluida) = apertura de Londres
input int      InpUltimaEntrada    = 12;    // no entra a partir de esta hora (aprobado: 12)
input int      InpCierre           = 22;    // cierra lo abierto a esta hora
input double   InpObjetivoR        = 2.5;   // objetivo en multiplos del riesgo (aprobado: 2,5)
input double   InpRangoMinAtr      = 0.3;   // rango minimo en ATR diario (si no, no opera)
input double   InpRangoMaxAtr      = 1.4;   // rango maximo en ATR diario (aprobado: 1,4)

input group    "--- Gestion de riesgo ---"
input double   InpRiskPercent          = 0.35;  // % del balance por operacion (aprobado: 0,35; x multiplicador de la app)
input double   InpMaxDailyDrawdownPct  = 4.0;   // circuit breaker diario (%)

input group    "--- Gestion de riesgo de cartera (docs/politica-de-riesgo.md) ---"
input double   InpMaxPortfolioRiskPercent = 4.0;   // riesgo abierto maximo, TODA la cartera (%)
input string   InpCorrelationGroup   = "AUDCAD,GBPAUD,GBPUSD"; // mismo grupo que PST_BollingerRsi_GBPUSD_H4
input double   InpMaxGroupRiskPercent  = 2.5;   // riesgo abierto maximo dentro del grupo (%)

input group    "--- Limites de cuenta FTMO (importe absoluto, docs/politica-de-riesgo.md) ---"
input double   InpAccountInitialBalance = 10000.0;  // balance INICIAL del reto FTMO, fijo -- no el balance de hoy
input double   InpMaxDailyLossAmount    = 500.0;    // perdida diaria maxima permitida (divisa de la cuenta)
input double   InpMaxTotalLossAmount    = 1000.0;   // perdida total maxima permitida desde InpAccountInitialBalance

//--------------------------------------------------------------- state
CTrade   trade;
int      handleAtrD1;
datetime lastBarTime = 0;
int      diaOperado = -1;        // day_of_year del ultimo dia en que ya se opero (o se descarto)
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

   if(InpRangoHasta <= InpRangoDesde || InpUltimaEntrada <= InpRangoHasta || InpCierre <= InpUltimaEntrada)
     {
      PST_Log(EA_Name, "ERROR: horas incoherentes (desde < hasta < ultima entrada < cierre).");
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

   PST_Log(EA_Name, StringFormat("Inicializado en %s %s. Magic=%d Rango %02d-%02d h, entrada hasta %02d h, cierre %02d h, objetivo %.1f R, rango %.1f-%.1f ATR D1, riesgo %.2f%%",
           _Symbol, EnumToString(PERIOD_CURRENT), InpMagicNumber, InpRangoDesde, InpRangoHasta,
           InpUltimaEntrada, InpCierre, InpObjetivoR, InpRangoMinAtr, InpRangoMaxAtr, InpRiskPercent));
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
// Maximo y minimo de las velas de hoy entre las horas [desde, hasta)
bool RangoDeHoy(const datetime hoy, double &alto, double &bajo)
  {
   datetime ini = hoy + InpRangoDesde * 3600, fin = hoy + InpRangoHasta * 3600 - 1;
   MqlRates r[];
   int n = CopyRates(_Symbol, PERIOD_CURRENT, ini, fin, r);
   if(n < 4)
      return false;
   alto = r[0].high;
   bajo = r[0].low;
   for(int i = 1; i < n; i++)
     {
      alto = MathMax(alto, r[i].high);
      bajo = MathMin(bajo, r[i].low);
     }
   return true;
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

   if(dt.hour < InpRangoHasta || dt.hour >= InpUltimaEntrada || diaOperado == dt.day_of_year)
      return;
   if(YaOperoHoy(hoy))
     {
      diaOperado = dt.day_of_year;
      return;
     }

   double alto, bajo, atr[];
   if(!RangoDeHoy(hoy, alto, bajo) || CopyBuffer(handleAtrD1, 0, 1, 1, atr) < 1 || atr[0] <= 0)
      return;
   double rango = alto - bajo;
   if(rango < InpRangoMinAtr * atr[0] || rango > InpRangoMaxAtr * atr[0])
     {
      diaOperado = dt.day_of_year;     // dia descartado por tamano del rango
      return;
     }

   double c1 = iClose(_Symbol, PERIOD_CURRENT, 1);
   bool wantLong = c1 > alto, wantShort = c1 < bajo;
   if(!wantLong && !wantShort)
      return;
   diaOperado = dt.day_of_year;         // la primera ruptura decide el dia, se opere o no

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
      double dist = ask - bajo;
      if(dist <= 0)
         return;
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
      double sl = NormalizeDouble(bajo, digits);
      double tp = InpObjetivoR > 0 ? NormalizeDouble(ask + InpObjetivoR * dist, digits) : 0;
      if(trade.Buy(lots, _Symbol, ask, sl, tp, EA_Name))
         PST_LogTrade(EA_Name, "OPEN_BUY", _Symbol, lots, ask, sl, tp, "ruptura al alza del rango asiatico");
      else
         PST_Log(EA_Name, "ERROR al abrir compra: " + IntegerToString(trade.ResultRetcode()));
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      double dist = alto - bid;
      if(dist <= 0)
         return;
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
      double sl = NormalizeDouble(alto, digits);
      double tp = InpObjetivoR > 0 ? NormalizeDouble(bid - InpObjetivoR * dist, digits) : 0;
      if(trade.Sell(lots, _Symbol, bid, sl, tp, EA_Name))
         PST_LogTrade(EA_Name, "OPEN_SELL", _Symbol, lots, bid, sl, tp, "ruptura a la baja del rango asiatico");
      else
         PST_Log(EA_Name, "ERROR al abrir venta: " + IntegerToString(trade.ResultRetcode()));
     }
  }

//+------------------------------------------------------------------+
double OnTester()
  {
   string fileName = StringFormat("PST_V2_OptResults\\%s_%s_%s.csv",
                                   EA_Name, _Symbol, EnumToString((ENUM_TIMEFRAMES)_Period));
   string header = "UltimaEntrada;ObjetivoR;RangoMaxAtr;NetProfit;ProfitFactor;Trades;Sharpe;MaxDDPercent;ExpectedPayoff";
   string line = StringFormat("%d;%.2f;%.2f;%.2f;%.3f;%d;%.3f;%.2f;%.2f",
                 InpUltimaEntrada, InpObjetivoR, InpRangoMaxAtr,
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
void OnTimer()
  {
   PST_Control_OnTimer(trade);
  }
//+------------------------------------------------------------------+
