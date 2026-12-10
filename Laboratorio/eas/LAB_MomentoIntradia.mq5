//+------------------------------------------------------------------+
//| LAB_MomentoIntradia.mq5 — EA de LABORATORIO (no se despliega en real)
//| Hipotesis (momento intradia, Gao-Han-Li-Zhou 2018): el rendimiento de la primera
//| media hora de la sesion de EE. UU. predice el signo de la ultima media hora.
//|  - Senal: cierre a las InpFinSenal (hh*100+mm, servidor) frente a la apertura de
//|    InpInicioSenal. Si |rendimiento| >= InpMinAtr x ATR D1, a las InpEntrada se abre
//|    a favor y se cierra a las InpSalida. Stop de emergencia InpStopAtr x ATR D1.
//|  - Horas de servidor FTMO: 16:30 apertura, 23:00 cierre de EE. UU.
//|  - Pensada para M5.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: momento intradia (1.a media hora -> ultima) ---"
input int      InpInicioSenal   = 1630;
input int      InpFinSenal      = 1700;
input int      InpEntrada       = 2230;
input int      InpSalida        = 2255;
input double   InpMinAtr        = 0.0;
input double   InpStopAtr       = 0.5;
input group    "--- Riesgo ---"
input double   InpRiskPercent   = 0.5;
input long     InpMagic         = 901401;

CTrade   trade;
int      hAtrD1;
datetime ultimaVela = 0;
int      dia = -1;
double   aperturaSenal = 0, rendSenal = 0;
bool     operadoHoy = false;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   hAtrD1 = iATR(_Symbol, PERIOD_D1, 14);
   return hAtrD1 == INVALID_HANDLE ? INIT_FAILED : INIT_SUCCEEDED;
  }

void OnDeinit(const int reason) { IndicatorRelease(hAtrD1); }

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
   MqlDateTime dt; TimeToStruct(t, dt);
   int hm = dt.hour * 100 + dt.min;
   if(dt.day_of_year != dia) { dia = dt.day_of_year; aperturaSenal = 0; rendSenal = 0; operadoHoy = false; }

   ulong ticket = MiPosicion();
   if(ticket > 0) { if(hm >= InpSalida) trade.PositionClose(ticket); return; }

   if(hm == InpInicioSenal) aperturaSenal = iOpen(_Symbol, PERIOD_CURRENT, 0);
   if(hm == InpFinSenal && aperturaSenal > 0) rendSenal = iOpen(_Symbol, PERIOD_CURRENT, 0) - aperturaSenal;
   if(hm < InpEntrada || hm >= InpSalida || operadoHoy || rendSenal == 0) return;
   operadoHoy = true;

   double atr[];
   if(CopyBuffer(hAtrD1, 0, 1, 1, atr) < 1 || atr[0] <= 0) return;
   if(MathAbs(rendSenal) < InpMinAtr * atr[0]) return;
   int    dig  = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt   = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double dist = InpStopAtr * atr[0];
   double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
   if(lotes <= 0) return;
   if(rendSenal > 0)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      trade.Buy(lotes, _Symbol, ask, NormalizeDouble(ask - dist, dig), 0, "LAB_MomentoIntradia");
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      trade.Sell(lotes, _Symbol, bid, NormalizeDouble(bid + dist, dig), 0, "LAB_MomentoIntradia");
     }
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
