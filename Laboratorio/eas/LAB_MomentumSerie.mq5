//+------------------------------------------------------------------+
//| LAB_MomentumSerie.mq5 — EA de LABORATORIO (no se despliega en real)
//| Hipotesis: momento de serie temporal. Si el precio esta por encima de donde estaba
//| hace L velas, tiende a seguir subiendo (y al reves). Siempre a favor del signo del
//| retorno de L velas, con una zona muerta de Z ATR para no dar vueltas en lateral;
//| cambia de lado solo cuando el signo cambia con claridad. Stop de proteccion a K ATR.
//| Muy pocas operaciones y muy largas: coste por operacion casi irrelevante.
//| Sin ancla horaria ni simbolo fijo: el mismo .ex5 se prueba en toda la cesta.
//| Sin PST_Control: solo para el Strategy Tester del Laboratorio.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: momento de serie temporal ---"
input int      InpLookback      = 120;   // velas hacia atras para medir el retorno
input double   InpZonaMuerta    = 0.5;   // en ATR: retorno minimo para tomar posicion
input group    "--- Riesgo ---"
input int      InpAtrPeriod     = 20;
input double   InpStopMult      = 4.0;   // stop de proteccion en ATR
input double   InpRiskPercent   = 0.5;
input long     InpMagic         = 900401;

CTrade   trade;
int      hAtr;
datetime ultimaVela = 0;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   hAtr = iATR(_Symbol, PERIOD_CURRENT, InpAtrPeriod);
   return hAtr == INVALID_HANDLE ? INIT_FAILED : INIT_SUCCEEDED;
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

void Abrir(bool largo, double atr)
  {
   int    dig  = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt   = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double dist = InpStopMult * atr;
   double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
   if(lotes <= 0) return;
   if(largo)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      trade.Buy(lotes, _Symbol, ask, NormalizeDouble(ask - dist, dig), 0, "LAB_MomentumSerie");
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      trade.Sell(lotes, _Symbol, bid, NormalizeDouble(bid + dist, dig), 0, "LAB_MomentumSerie");
     }
  }

void OnTick()
  {
   datetime t = iTime(_Symbol, PERIOD_CURRENT, 0);
   if(t == ultimaVela) return;
   ultimaVela = t;
   if(Bars(_Symbol, PERIOD_CURRENT) < InpLookback + 5) return;

   double atr[];
   if(CopyBuffer(hAtr, 0, 1, 1, atr) < 1 || atr[0] <= 0) return;
   double ret = iClose(_Symbol, PERIOD_CURRENT, 1) - iClose(_Symbol, PERIOD_CURRENT, 1 + InpLookback);
   int senal = ret > InpZonaMuerta * atr[0] ? 1 : (ret < -InpZonaMuerta * atr[0] ? -1 : 0);

   ulong ticket = MiPosicion();
   if(ticket > 0)
     {
      long tipo = PositionGetInteger(POSITION_TYPE);
      bool contraria = (tipo == POSITION_TYPE_BUY && senal < 0) || (tipo == POSITION_TYPE_SELL && senal > 0);
      if(!contraria) return;
      if(!trade.PositionClose(ticket)) return;
     }
   if(senal != 0) Abrir(senal > 0, atr[0]);
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
