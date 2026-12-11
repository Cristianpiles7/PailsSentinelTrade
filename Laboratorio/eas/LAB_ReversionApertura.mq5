//+------------------------------------------------------------------+
//| LAB_ReversionApertura.mq5 — EA de LABORATORIO (no se despliega en real)
//| Hipotesis: en indices, cuando a media sesion el precio se ha alejado mucho de la
//| apertura de la sesion, tiende a volver hacia ella antes del cierre.
//|  - A partir de InpHoraDecision (servidor) y hasta InpUltimaEntrada, en cada cierre de
//|    vela: si |cierre - apertura de la sesion| >= InpDistAtr x ATR(14) diario, entra en
//|    contra del movimiento; objetivo = apertura de la sesion; stop InpStopAtr x ATR mas alla.
//|  - Una operacion al dia. Cierra a InpCierreHora:InpCierreMin.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: vuelta a la apertura de la sesion (hora de servidor) ---"
input int      InpHoraApertura  = 16;
input int      InpMinApertura   = 30;
input int      InpHoraDecision  = 18;    // no mira antes de esta hora
input int      InpUltimaEntrada = 21;    // ni despues de esta
input double   InpDistAtr       = 0.6;   // alejamiento minimo de la apertura, en ATR diario
input double   InpStopAtr       = 0.4;   // stop mas alla de la entrada, en ATR diario
input int      InpCierreHora    = 22;
input int      InpCierreMin     = 45;
input group    "--- Riesgo ---"
input double   InpRiskPercent   = 0.5;
input long     InpMagic         = 900901;

CTrade   trade;
int      hAtr;
datetime ultimaVela = 0;
int      diaOperado = -1;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   hAtr = iATR(_Symbol, PERIOD_D1, 14);
   if(hAtr == INVALID_HANDLE || InpUltimaEntrada <= InpHoraDecision) return INIT_PARAMETERS_INCORRECT;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason) { IndicatorRelease(hAtr); }

ulong MiPosicion()
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong t = PositionGetTicket(i);
      if(t > 0 && PositionGetString(POSITION_SYMBOL) == _Symbol && PositionGetInteger(POSITION_MAGIC) == InpMagic)
         return t;
     }
   return 0;
  }

void OnTick()
  {
   datetime t = iTime(_Symbol, PERIOD_CURRENT, 0);
   if(t == ultimaVela) return;
   ultimaVela = t;
   MqlDateTime dt;
   TimeToStruct(t, dt);
   int minutoDia = dt.hour * 60 + dt.min;

   ulong ticket = MiPosicion();
   if(ticket > 0)
     {
      if(minutoDia >= InpCierreHora * 60 + InpCierreMin) trade.PositionClose(ticket);
      return;
     }
   if(diaOperado == dt.day_of_year || dt.hour < InpHoraDecision || dt.hour >= InpUltimaEntrada) return;

   datetime hoy = t - (dt.hour * 3600 + dt.min * 60 + dt.sec);
   datetime ini = hoy + InpHoraApertura * 3600 + InpMinApertura * 60;
   MqlRates r[];
   if(CopyRates(_Symbol, PERIOD_CURRENT, ini, ini + PeriodSeconds(PERIOD_CURRENT) - 1, r) < 1) return;
   double apertura = r[0].open;
   double atr[];
   if(CopyBuffer(hAtr, 0, 1, 1, atr) < 1 || atr[0] <= 0) return;
   double c1 = iClose(_Symbol, PERIOD_CURRENT, 1);
   double dif = c1 - apertura;
   if(MathAbs(dif) < InpDistAtr * atr[0]) return;
   diaOperado = dt.day_of_year;

   int    dig = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt  = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double dist = InpStopAtr * atr[0];
   double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
   if(lotes <= 0) return;
   if(dif < 0)        // ha caido: compra hacia la apertura
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      if(apertura <= ask) return;
      trade.Buy(lotes, _Symbol, ask, NormalizeDouble(ask - dist, dig), NormalizeDouble(apertura, dig), "LAB_ReversionApertura");
     }
   else               // ha subido: vende hacia la apertura
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      if(apertura >= bid) return;
      trade.Sell(lotes, _Symbol, bid, NormalizeDouble(bid + dist, dig), NormalizeDouble(apertura, dig), "LAB_ReversionApertura");
     }
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
